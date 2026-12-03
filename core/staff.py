"""Administrator area. Only platform admins (role=admin or superuser) get in."""
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from notify import messages as notify_messages
from notify.models import EmailLog
from opportunities.models import Category, Opportunity, Registration
from organisations.models import Organisation

from .models import AuditLog, Report, audit


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_platform_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


@admin_required
def home(request):
    now = timezone.now()
    stats = {
        "volunteers": User.objects.filter(role=User.VOLUNTEER).count(),
        "orgs": Organisation.objects.count(),
        "orgs_pending": Organisation.objects.filter(verification_status=Organisation.PENDING).count(),
        "live": Opportunity.objects.public().count(),
        "confirmed_upcoming": Registration.objects.filter(status=Registration.CONFIRMED, shift__start_datetime__gt=now).count(),
        "attended": Registration.objects.filter(status=Registration.ATTENDED).count(),
        "reports_open": Report.objects.filter(status=Report.OPEN).count(),
        "emails_failed": EmailLog.objects.filter(status=EmailLog.FAILED).count(),
        "emails_dev": EmailLog.objects.filter(status=EmailLog.DEV).count(),
    }
    return render(request, "staff/home.html", {"stats": stats, "recent": AuditLog.objects.select_related("actor")[:12],
                                               "pending_orgs": Organisation.objects.filter(verification_status=Organisation.PENDING)[:8]})


@admin_required
def organisations(request):
    status = request.GET.get("status", "")
    qs = Organisation.objects.select_related("owner").annotate(n_opps=Count("opportunities")).order_by("verification_status", "-created_at")
    if status:
        qs = qs.filter(verification_status=status)
    return render(request, "staff/organisations.html", {"orgs": qs, "status": status, "statuses": Organisation.STATUSES})


@admin_required
@require_POST
def organisation_action(request, pk):
    """Verification is a deliberate human decision, recorded with who/when/why."""
    org = get_object_or_404(Organisation, pk=pk)
    action, note = request.POST.get("action"), request.POST.get("note", "")[:300]
    new = {"verify": Organisation.VERIFIED, "reject": Organisation.REJECTED, "suspend": Organisation.SUSPENDED,
           "reset": Organisation.PENDING}.get(action)
    if not new:
        return redirect("staff_orgs")
    if new == Organisation.VERIFIED and not note:
        messages.error(request, "Add a short note on how you verified them (e.g. 'Checked Charities Register CC12345').")
        return redirect("staff_orgs")
    org.verification_status, org.verification_note = new, note
    org.verified_by, org.verified_at = (request.user, timezone.now()) if new == Organisation.VERIFIED else (None, None)
    org.save()
    if new == Organisation.SUSPENDED:
        org.opportunities.filter(status__in=[Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED]).update(status=Opportunity.DRAFT)
    audit(request.user, f"organisation.{action}", org, note=note)
    notify_messages.org_verification_update(org)
    messages.success(request, f"{org.name}: {org.get_verification_status_display()}.")
    return redirect(request.POST.get("next") or "staff_orgs")


@admin_required
def users(request):
    q = request.GET.get("q", "").strip()
    qs = User.objects.order_by("-date_joined")
    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(volunteer_profile__full_name__icontains=q))
    return render(request, "staff/users.html", {"users": qs[:200], "q": q})


@admin_required
@require_POST
def user_action(request, pk):
    user = get_object_or_404(User, pk=pk)
    if user.is_platform_admin:
        messages.error(request, "Administrators can't be suspended here.")
        return redirect("staff_users")
    user.is_active = request.POST.get("action") == "reactivate"
    user.save(update_fields=["is_active"])
    audit(request.user, "user.reactivated" if user.is_active else "user.suspended", user)
    messages.success(request, f"{user.email} {'reactivated' if user.is_active else 'suspended'}.")
    return redirect("staff_users")


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "slug", "icon", "description", "keywords", "active", "order"]


@admin_required
def categories(request):
    edit = Category.objects.filter(pk=request.GET.get("edit")).first()
    form = CategoryForm(request.POST or None, instance=edit)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        audit(request.user, "category.saved", cat)
        messages.success(request, "Category saved.")
        return redirect("staff_categories")
    cats = Category.objects.annotate(n=Count("opportunities"))
    return render(request, "staff/categories.html", {"cats": cats, "form": form, "edit": edit})


@admin_required
def opportunities(request):
    qs = Opportunity.objects.select_related("organisation", "category").annotate(n_reports=Count("reports")).order_by("-created_at")
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    return render(request, "staff/opportunities.html", {"opps": qs[:200], "statuses": Opportunity.STATUSES})


@admin_required
def reports(request):
    if request.method == "POST":
        rep = get_object_or_404(Report, pk=request.POST.get("report"))
        action = request.POST.get("action")
        rep.status = Report.RESOLVED if action in ("resolve", "unpublish") else Report.DISMISSED
        rep.resolution_note = request.POST.get("note", "")[:300]
        rep.save()
        if action == "unpublish":
            Opportunity.objects.filter(pk=rep.opportunity_id, status__in=[Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED]).update(status=Opportunity.DRAFT)
        audit(request.user, f"report.{action}", rep, opportunity=rep.opportunity_id)
        messages.success(request, "Report updated.")
        return redirect("staff_reports")
    return render(request, "staff/reports.html", {"reports": Report.objects.select_related("opportunity__organisation", "reporter")[:200]})


@admin_required
def audit_log(request):
    qs = AuditLog.objects.select_related("actor")
    if request.GET.get("entity"):
        qs = qs.filter(entity_type=request.GET["entity"])
    return render(request, "staff/audit.html", {"logs": qs[:300]})


@admin_required
def emails(request):
    if request.method == "POST":
        from notify.email import retry_failed
        n = retry_failed()
        messages.info(request, f"Retried failed emails: {n} delivered.")
        return redirect("staff_emails")
    return render(request, "staff/emails.html", {"logs": EmailLog.objects.all()[:200]})
