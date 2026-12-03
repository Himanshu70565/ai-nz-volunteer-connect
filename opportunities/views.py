import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core import nz_places
from core.geo import haversine_km, in_nz
from core.models import Report
from notify.calendar import google_calendar_url, ics_for, location_text
from organisations.models import Organisation

from . import services
from .forms import FilterForm, JoinForm
from .models import Category, Opportunity, Registration, Shift
from .search import SearchParams, explain_match, search

EXAMPLE_PROMPTS = [
    "I'm free tomorrow from 10 AM to 2 PM. Find volunteering near Wellington.",
    "Weekend volunteering with animals",
    "I can help with community events on Saturday",
    "Environmental volunteering near me",
    "I'm a software developer. How can I volunteer my skills?",
]
SAMPLE_STORIES = [
    ("Mere, Porirua", "I signed up for one beach clean-up on a whim. Three months later I'm coordinating them. Best Saturday mornings of my life."),
    ("Raj, Hamilton", "As a new migrant, volunteering at the food bank helped me meet people and feel at home. Everyone was so welcoming."),
    ("Sophie, Dunedin", "I only had two hours a week, and that was enough. The kids I tutor make every one of them worth it."),
]


def saved_location(request):
    return request.session.get("location")


def _distance(opp, loc):
    if loc and opp.latitude is not None:
        return haversine_km(loc["lat"], loc["lng"], opp.latitude, opp.longitude)
    return None


def home(request):
    loc = saved_location(request)
    upcoming = list(search(SearchParams(sort="soonest"))[:6])
    nearby = []
    if loc:
        nearby = list(search(SearchParams(lat=loc["lat"], lng=loc["lng"], place=loc.get("name", ""), radius_km=30, sort="nearest"))[:6])
    cats = Category.objects.filter(active=True).annotate(
        n=Count("opportunities", filter=Q(opportunities__in=Opportunity.objects.public().filter(status="published")))
    )
    orgs = (Organisation.objects.filter(verification_status=Organisation.VERIFIED)
            .annotate(open_roles=Count("opportunities", filter=Q(opportunities__in=Opportunity.objects.public().filter(status="published"))))
            .filter(open_roles__gt=0).order_by("-open_roles")[:6])
    stats = Opportunity.objects.public().aggregate(n=Count("id", distinct=True))
    places_open = sum(o.available_positions for o in Opportunity.objects.public().prefetch_related("shifts"))
    return render(request, "opp/home.html", {
        "upcoming": upcoming, "nearby": nearby, "location": loc, "categories": cats, "orgs": orgs,
        "examples": EXAMPLE_PROMPTS, "stories": SAMPLE_STORIES, "open_count": stats["n"], "places_open": places_open,
        "cities": nz_places.CITIES,
    })


def opportunity_list(request):
    form = FilterForm(request.GET or None)
    form.is_valid()
    params = form.to_params(fallback_location=saved_location(request))
    if params.sort == "nearest" and not params.has_location:
        params.sort = "soonest"
    qs = search(params)
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    for o in page:
        o.reasons = explain_match(o, params) if (params.date_from or params.categories or params.has_location) else []
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "opp/list.html", {
        "form": form, "page": page, "params": params, "total": page.paginator.count, "query": query.urlencode(),
        "location_not_found": getattr(form, "location_not_found", ""), "places": [p[0] for p in nz_places.PLACES],
    })


@require_POST
def set_location(request):
    """Stores an approximate location in the session only when the visitor shares it.
    Coordinates are rounded (~1 km) and never saved to their account automatically."""
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        data = {}
    if data.get("clear"):
        request.session.pop("location", None)
        return JsonResponse({"ok": True})
    if data.get("place"):
        loc = nz_places.lookup(data["place"]) or nz_places.find_in_text(data["place"])
        if not loc:
            from core.geo import geocode
            loc = geocode(data["place"])
        if not loc:
            return JsonResponse({"ok": False, "error": "We couldn't find that place in Aotearoa. Try a nearby town or city."}, status=404)
        lat, lng, name = loc["lat"], loc["lng"], loc["name"]
    else:
        try:
            lat, lng = round(float(data["lat"]), 2), round(float(data["lng"]), 2)
        except (KeyError, TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Location missing"}, status=400)
        if not in_nz(lat, lng):
            return JsonResponse({"ok": False, "error": "It looks like you're outside New Zealand. Search by a place name instead."}, status=400)
        name = f"near {nz_places.nearest(lat, lng)}"
    request.session["location"] = {"lat": lat, "lng": lng, "name": name}
    return JsonResponse({"ok": True, "name": name, "lat": lat, "lng": lng})


def _get_visible(request, pk):
    opp = get_object_or_404(Opportunity.objects.select_related("organisation", "category").prefetch_related("shifts"), pk=pk)
    u = request.user
    owner = u.is_authenticated and (u.is_platform_admin or (u.is_org and opp.organisation.owner_id == u.pk))
    involved = u.is_authenticated and opp.registrations.filter(volunteer=u).exists()
    if not (opp.is_public or owner or involved):
        raise Http404("This opportunity isn't available.")
    return opp, owner


def opportunity_detail(request, pk, slug=None):
    opp, is_owner = _get_visible(request, pk)
    if slug != opp.slug:
        return redirect(opp.get_absolute_url(), permanent=True)
    now = timezone.now()
    shifts = [s for s in opp.shifts.all() if s.start_datetime > now and s.status != Shift.CANCELLED]
    mine = {}
    if request.user.is_authenticated:
        mine = {r.shift_id: r for r in opp.registrations.filter(volunteer=request.user, status__in=Registration.ACTIVE)}
    loc = saved_location(request)
    return render(request, "opp/detail.html", {
        "opp": opp, "shifts": shifts, "mine": mine, "is_owner": is_owner, "distance": _distance(opp, loc), "location": loc,
        "more": search(SearchParams(categories=[opp.category.slug])).exclude(pk=opp.pk)[:3],
        "report_reasons": Report.REASONS, "location_text": location_text(opp),
    })


@login_required
def join(request, pk):
    """The confirmation flow. Login is required; Django returns people here after signing in."""
    opp, _ = _get_visible(request, pk)
    user = request.user
    if not user.is_volunteer:
        messages.info(request, "Organisation and admin accounts can't sign up as volunteers. Use a personal volunteer account.")
        return redirect(opp)
    now = timezone.now()
    shifts = [s for s in opp.shifts.all() if s.start_datetime > now and s.status == Shift.OPEN and s.available > 0]
    taken = set(opp.registrations.filter(volunteer=user, status__in=Registration.ACTIVE).values_list("shift_id", flat=True))
    shifts = [s for s in shifts if s.pk not in taken]
    if taken and not shifts:
        messages.info(request, "You're already signed up for this one. Thank you!")
        return redirect("volunteer_dashboard")
    if not opp.accepting_signups or not shifts:
        messages.warning(request, "We couldn't find a place just yet. This opportunity is full or no longer taking sign-ups.")
        return redirect(opp)
    prof = getattr(user, "volunteer_profile", None)
    has_emergency = bool(prof and prof.emergency_contact_name and prof.emergency_contact_phone)
    initial = {"share_phone": bool(prof and prof.share_phone_with_orgs)}
    if request.GET.get("shift"):
        initial["shift"] = request.GET["shift"]
    form = JoinForm(request.POST or None, shifts=shifts, need_emergency=opp.emergency_contact_required, has_emergency=has_emergency, initial=initial)
    if request.method == "POST" and form.is_valid():
        if not user.email_verified:
            messages.warning(request, "Please confirm your email address first. We've put a button at the top of the page to resend the link.")
        elif opp.emergency_contact_required and not has_emergency:
            messages.warning(request, "This role needs an emergency contact. Please add one to your profile, then come back.")
        else:
            shift = next((s for s in shifts if s.pk == form.cleaned_data["shift"]), None)
            try:
                reg = services.register(user, shift, note=form.cleaned_data["note"], share_phone=form.cleaned_data["share_phone"],
                                        share_emergency_contact=form.cleaned_data.get("share_emergency_contact", False), acknowledged=True)
            except services.RegistrationError as e:
                messages.warning(request, e.message)
                return redirect(opp) if isinstance(e, (services.ShiftFull, services.NotAccepting)) else redirect("volunteer_dashboard")
            return redirect("registration_done", reg.pk)
    return render(request, "opp/join.html", {"opp": opp, "form": form, "profile": prof, "has_emergency": has_emergency})


@login_required
def registration_done(request, pk):
    reg = get_object_or_404(Registration.objects.select_related("opportunity__organisation", "shift"), pk=pk, volunteer=request.user)
    from notify.models import EmailLog
    email = EmailLog.objects.filter(dedupe_key=f"{'confirmed' if reg.status == reg.CONFIRMED else 'pending'}:{reg.pk}").first()
    return render(request, "opp/done.html", {"reg": reg, "gcal": google_calendar_url(reg.shift), "email": email,
                                             "location_text": location_text(reg.opportunity)})


@login_required
def volunteer_dashboard(request):
    user = request.user
    if user.is_org:
        return redirect("org_dashboard")
    now = timezone.now()
    regs = user.registrations.select_related("opportunity__organisation", "opportunity__category", "shift")
    upcoming = [r for r in regs if r.status == Registration.CONFIRMED and r.shift.end_datetime > now]
    upcoming.sort(key=lambda r: r.shift.start_datetime)
    pending = [r for r in regs if r.status == Registration.PENDING]
    history = [r for r in regs if r not in upcoming and r not in pending]
    for r in upcoming:
        r.gcal = google_calendar_url(r.shift)
    attended = [r for r in regs if r.status == Registration.ATTENDED]
    impact = {
        "hours": round(sum(r.shift.hours for r in attended), 1),
        "events": len(attended),
        "orgs": len({r.opportunity.organisation_id for r in attended}),
    }
    prof = getattr(user, "volunteer_profile", None)
    suggestions = []
    if prof and prof.interests:
        p = SearchParams(categories=prof.interests, sort="soonest")
        if prof.latitude is not None:
            p.lat, p.lng, p.radius_km, p.place = prof.latitude, prof.longitude, 40, prof.city
        suggestions = list(search(p).exclude(registrations__volunteer=user, registrations__status__in=Registration.ACTIVE)[:3])
    return render(request, "opp/dashboard.html", {"upcoming": upcoming, "pending": pending, "history": history, "impact": impact,
                                                  "profile": prof, "suggestions": suggestions})


@login_required
def cancel_registration(request, pk):
    reg = get_object_or_404(Registration.objects.select_related("opportunity__organisation", "shift"), pk=pk, volunteer=request.user)
    if reg.status not in Registration.ACTIVE:
        messages.info(request, "This registration isn't active any more.")
        return redirect("volunteer_dashboard")
    late = services.is_late_cancellation(reg)
    if request.method == "POST":
        _, changed = services.cancel_registration(reg, request.user, request.POST.get("reason", "")[:300])
        if changed:
            messages.success(request, "You've withdrawn. Thanks for letting us know early: your place is now open for someone else.")
        return redirect("volunteer_dashboard")
    return render(request, "opp/cancel.html", {"reg": reg, "late": late})


@login_required
def registration_ics(request, pk):
    reg = get_object_or_404(Registration.objects.select_related("opportunity__organisation", "shift"), pk=pk, volunteer=request.user)
    resp = HttpResponse(ics_for(reg, cancelled=reg.status == Registration.CANCELLED), content_type="text/calendar; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="volunteering-{reg.pk}.ics"'
    return resp


@require_POST
def report_listing(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk)
    reason = request.POST.get("reason")
    if reason not in dict(Report.REASONS):
        messages.error(request, "Please choose a reason.")
    else:
        Report.objects.create(opportunity=opp, reporter=request.user if request.user.is_authenticated else None,
                              reason=reason, details=request.POST.get("details", "")[:2000])
        messages.success(request, "Thank you. Our team will review this listing.")
    return redirect(opp)


def organisation_public(request, pk):
    org = get_object_or_404(Organisation, pk=pk, verification_status=Organisation.VERIFIED)
    opps = search(SearchParams(organisation_id=org.pk, has_places=False))
    return render(request, "opp/organisation.html", {"org": org, "opps": opps})


@login_required
def notifications(request):
    items = request.user.notifications.all()[:100]
    if request.method == "POST":
        request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
        return redirect("notifications")
    return render(request, "opp/notifications.html", {"items": items})


def privacy(request):
    return render(request, "privacy.html")
