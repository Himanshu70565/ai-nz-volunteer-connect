import csv
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import audit
from opportunities import services
from opportunities.models import Opportunity, Registration, Shift

from accounts.forms import PreferencesForm
from ai import listing

from .forms import OpportunityForm, OrganisationForm, ShiftFormSet
from .models import Organisation


def org_required(view):
    """Organisation accounts only; each one sees only its own organisation."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_org or not hasattr(request.user, "organisation"):
            messages.info(request, "That area is for organisation accounts.")
            return redirect("after_login")
        request.org = request.user.organisation
        return view(request, *args, **kwargs)
    return wrapper


def _own_opportunity(request, pk):
    return get_object_or_404(Opportunity.objects.prefetch_related("shifts"), pk=pk, organisation=request.org)


@org_required
def dashboard(request):
    org = request.org
    now = timezone.now()
    opps = list(org.opportunities.select_related("category").prefetch_related("shifts").order_by("-start_datetime"))
    active = [o for o in opps if o.status in (Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED) and o.end_datetime and o.end_datetime > now]
    stats = {
        "published": sum(1 for o in opps if o.published_at),
        "active": len(active),
        "confirmed": Registration.objects.filter(opportunity__organisation=org, status=Registration.CONFIRMED, shift__end_datetime__gt=now).count(),
        "remaining": sum(o.available_positions for o in active),
        "pending": Registration.objects.filter(opportunity__organisation=org, status=Registration.PENDING).count(),
        "completed": sum(1 for o in opps if o.status == Opportunity.COMPLETED),
    }
    upcoming = (Shift.objects.filter(opportunity__organisation=org, start_datetime__gt=now).exclude(status=Shift.CANCELLED)
                .select_related("opportunity").order_by("start_datetime")[:6])
    return render(request, "org/dashboard.html", {"org": org, "opps": opps, "stats": stats, "upcoming": upcoming})


@org_required
def profile(request):
    form = OrganisationForm(request.POST or None, request.FILES or None, instance=request.org)
    prefs = PreferencesForm(request.POST or None, instance=request.user, prefix="n")
    if request.method == "POST" and form.is_valid() and prefs.is_valid():
        form.save()
        prefs.save()
        audit(request.user, "organisation.updated", request.org)
        messages.success(request, "Your organisation profile is saved.")
        return redirect("org_dashboard")
    return render(request, "org/profile.html", {"form": form, "org": request.org, "prefs": prefs})


def _save_opportunity(request, opp=None):
    org = request.org
    creating = opp is None
    opp = opp or Opportunity(organisation=org)
    if opp.status in (Opportunity.CANCELLED, Opportunity.COMPLETED, Opportunity.EXPIRED):
        messages.info(request, "Finished or cancelled opportunities can't be edited. Duplicate it into a new one instead.")
        return redirect("org_opportunity", opp.pk)
    form = OpportunityForm(request.POST or None, request.FILES or None, instance=opp, organisation=org)
    shifts = ShiftFormSet(request.POST or None, instance=opp, prefix="shifts")
    if request.method == "POST" and form.is_valid() and shifts.is_valid():
        with transaction.atomic():
            opp = form.save()
            shifts.instance = opp
            shifts.save()
            services.refresh_dates(opp)
            services.recompute_status(opp)
            audit(request.user, "opportunity.created" if creating else "opportunity.updated", opp)
        action = request.POST.get("then")
        if action == "publish":
            try:
                services.publish(opp, request.user)
                messages.success(request, "It's live! Volunteers can now find and join your opportunity.")
            except services.NotAllowed as e:
                messages.warning(request, f"Saved as a draft. {e.message}")
        else:
            messages.success(request, "Saved.")
        return redirect("org_opportunity", opp.pk)
    return render(request, "org/opportunity_form.html", {"form": form, "shifts": shifts, "opp": opp if opp.pk else None, "org": org})


@org_required
def opportunity_create(request):
    source = request.GET.get("from")
    if source and request.method == "GET":
        original = _own_opportunity(request, source)
        copy = Opportunity(organisation=request.org)
        for f in OpportunityForm.Meta.fields:
            setattr(copy, f, getattr(original, f))
        copy.title = f"{original.title} (copy)"
        form = OpportunityForm(instance=copy, organisation=request.org)
        return render(request, "org/opportunity_form.html", {"form": form, "shifts": ShiftFormSet(prefix="shifts"), "opp": None, "org": request.org})
    return _save_opportunity(request)


@org_required
@require_POST
def opportunity_draft(request):
    """AI listing writer: a rough note → the normal create form, pre-filled. Nothing is saved until they click Save."""
    note = request.POST.get("note", "").strip()
    if len(note) < 10:
        messages.info(request, "Tell us a little more: what's happening, where, when and how many people you need.")
        return redirect("org_opportunity_new")
    result = listing.draft(note, request.org)
    form = OpportunityForm(instance=Opportunity(organisation=request.org), organisation=request.org,
                           initial={k: v for k, v in result.values.items() if v not in ("", None, [])})
    formset_class = type("DraftShiftFormSet", (ShiftFormSet,), {"extra": max(1, len(result.shifts))})
    shifts = formset_class(prefix="shifts", initial=[{k: v for k, v in s.items() if v is not None} for s in result.shifts])
    audit(request.user, "opportunity.ai_drafted", request.org)
    return render(request, "org/opportunity_form.html", {"form": form, "shifts": shifts, "opp": None, "org": request.org,
                                                         "ai_draft": result, "note": note})


@org_required
def opportunity_edit(request, pk):
    return _save_opportunity(request, _own_opportunity(request, pk))


@org_required
def opportunity_manage(request, pk):
    opp = _own_opportunity(request, pk)
    regs = (opp.registrations.select_related("volunteer__volunteer_profile", "shift")
            .order_by("shift__start_datetime", "status", "created_at"))
    status = request.GET.get("status", "active")
    if status == "active":
        regs = regs.filter(status__in=[Registration.PENDING, Registration.CONFIRMED, Registration.ATTENDED, Registration.NO_SHOW])
    can_publish, why = services.can_publish(opp)
    return render(request, "org/opportunity_manage.html", {
        "opp": opp, "regs": regs, "status": status, "can_publish": can_publish, "publish_blocker": why, "now": timezone.now(),
    })


@org_required
@require_POST
def opportunity_action(request, pk):
    opp = _own_opportunity(request, pk)
    action = request.POST.get("action")
    try:
        if action == "publish":
            services.publish(opp, request.user)
            messages.success(request, "It's live! Volunteers can now find and join your opportunity.")
        elif action == "unpublish":
            services.unpublish(opp, request.user)
            messages.info(request, "Moved back to draft. Existing volunteers keep their places.")
        elif action == "cancel":
            affected = services.cancel_opportunity(opp, request.user, request.POST.get("reason", ""))
            messages.info(request, f"Cancelled. We've let {len(affected)} volunteer{'s' if len(affected) != 1 else ''} know.")
        elif action == "complete":
            services.complete_opportunity(opp, request.user)
            messages.success(request, "Marked as completed. Thank you for bringing people together! Adjust attendance below if anyone didn't make it.")
    except services.NotAllowed as e:
        messages.warning(request, e.message)
    return redirect("org_opportunity", opp.pk)


@org_required
@require_POST
def registration_action(request, pk):
    reg = get_object_or_404(Registration.objects.select_related("opportunity", "shift"), pk=pk, opportunity__organisation=request.org)
    action = request.POST.get("action")
    try:
        if action == "approve":
            services.approve(reg, request.user)
            messages.success(request, "Confirmed. One more person has joined the team!")
        elif action == "reject":
            services.reject(reg, request.user)
            messages.info(request, "We've let them know, kindly.")
        elif action in ("attended", "no_show"):
            services.mark_attendance(reg, request.user, action == "attended")
        elif action == "remove":
            services.cancel_registration(reg, request.user, request.POST.get("reason", "Removed by the organisation"))
            messages.info(request, "Removed. Their place is open again.")
    except services.RegistrationError as e:
        messages.warning(request, e.message)
    return redirect("org_opportunity", reg.opportunity_id)


@org_required
def volunteers_csv(request, pk):
    """Only the information each volunteer agreed to share for this event."""
    opp = _own_opportunity(request, pk)
    audit(request.user, "volunteers.exported", opp)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="volunteers-{opp.pk}.csv"'
    w = csv.writer(resp)
    w.writerow(["Name", "Email", "Phone", "Emergency contact", "Skills", "Shift start", "Status", "Registered", "Note"])
    for r in opp.registrations.exclude(status__in=[Registration.CANCELLED, Registration.REJECTED]).select_related("volunteer__volunteer_profile", "shift"):
        p = getattr(r.volunteer, "volunteer_profile", None)
        w.writerow([_csv_safe(str(x)) for x in [
            r.volunteer.display_name, r.volunteer.email,
            (p.phone if (p and r.share_phone) else ""),
            (f"{p.emergency_contact_name} {p.emergency_contact_phone}" if (p and r.share_emergency_contact) else ""),
            ", ".join(p.skills) if p else "", timezone.localtime(r.shift.start_datetime).strftime("%Y-%m-%d %H:%M"),
            r.get_status_display(), timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M"),
            r.note_to_organisation,
        ]])
    return resp


def _csv_safe(text):
    """Neutralise spreadsheet formula injection."""
    return "'" + text if text and text[0] in "=+-@\t\r" else text
