import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.models import audit
from notify import messages as notify_messages
from opportunities import services
from opportunities.models import Registration

from .forms import OrganisationSignupForm, PreferencesForm, VolunteerProfileForm, VolunteerSignupForm
from .models import User, VolunteerProfile

VERIFY_SALT = "verify-email"


def safe_next(request, default=""):
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt.startswith("/") and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return nxt
    return default


def send_verification(request, user):
    token = signing.dumps({"u": user.pk, "e": user.email}, salt=VERIFY_SALT)
    link = request.build_absolute_uri(reverse("verify_email", args=[token]))
    log = notify_messages.verify_email(user, link)
    if settings.DEBUG and log.status == log.DEV:
        request.session["dev_verify_link"] = link  # development convenience only: shown in a labelled banner
    return log


def _signup(request, form_cls, template, role_label):
    if request.user.is_authenticated:
        return redirect("after_login")
    nxt = safe_next(request)
    form = form_cls(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        audit(user, "account.created", user, role=user.role)
        send_verification(request, user)
        messages.success(request, "Welcome aboard! We've sent a link to confirm your email." if user.is_volunteer
                         else "Welcome! Tell us a bit more about your organisation so we can verify it.")
        if nxt:
            return redirect(nxt)
        return redirect("org_profile" if user.is_org else "volunteer_dashboard")
    return render(request, template, {"form": form, "next": nxt, "role_label": role_label})


def signup_volunteer(request):
    return _signup(request, VolunteerSignupForm, "account/signup.html", "volunteer")


def signup_organisation(request):
    return _signup(request, OrganisationSignupForm, "account/signup.html", "organisation")


def after_login(request):
    if not request.user.is_authenticated:
        return redirect("login")
    u = request.user
    if u.is_platform_admin:
        return redirect("staff_home")
    return redirect("org_dashboard" if u.is_org else "volunteer_dashboard")


def verify_email(request, token):
    try:
        data = signing.loads(token, salt=VERIFY_SALT, max_age=60 * 60 * 24 * 3)
        user = User.objects.get(pk=data["u"], email=data["e"])
    except (signing.BadSignature, User.DoesNotExist):
        messages.error(request, "That link has expired or isn't valid. Sign in and we'll send you a fresh one.")
        return redirect("login")
    if not user.email_verified_at:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])
        audit(user, "account.email_verified", user)
    request.session.pop("dev_verify_link", None)
    messages.success(request, "Thanks, your email is confirmed. You're all set!")
    return redirect("after_login" if request.user.is_authenticated else "login")


@login_required
@require_POST
def resend_verification(request):
    if not request.user.email_verified:
        send_verification(request, request.user)
        messages.info(request, "We've sent a new confirmation link.")
    return redirect(safe_next(request, "/"))


@login_required
def profile(request):
    user = request.user
    if user.is_org:
        return redirect("org_profile")
    prof, _ = VolunteerProfile.objects.get_or_create(user=user, defaults={"full_name": user.display_name})
    form = VolunteerProfileForm(request.POST or None, request.FILES or None, instance=prof, prefix="p")
    prefs = PreferencesForm(request.POST or None, instance=user, prefix="n")
    if request.method == "POST" and form.is_valid() and prefs.is_valid():
        form.save()
        prefs.save()
        messages.success(request, "Your profile is updated. Thanks for keeping it fresh!")
        return redirect("profile")
    return render(request, "account/profile.html", {"form": form, "prefs": prefs})


@login_required
def export_data(request):
    """Privacy Act 2020: people can access the information we hold about them."""
    u = request.user
    prof = getattr(u, "volunteer_profile", None)
    data = {
        "account": {"email": u.email, "role": u.role, "joined": u.date_joined.isoformat(),
                    "email_verified": bool(u.email_verified_at)},
        "profile": prof and {f.name: getattr(prof, f.name) for f in prof._meta.fields if f.name not in ("id", "user", "profile_image")},
        "registrations": [
            {"opportunity": r.opportunity.title, "organisation": r.opportunity.organisation.name, "status": r.status,
             "shift_start": r.shift.start_datetime.isoformat(), "created": r.created_at.isoformat(),
             "cancelled_at": r.cancelled_at.isoformat() if r.cancelled_at else None}
            for r in u.registrations.select_related("opportunity__organisation", "shift")
        ],
        "notifications": [{"title": n.title, "created": n.created_at.isoformat()} for n in u.notifications.all()[:200]],
    }
    resp = HttpResponse(json.dumps(data, indent=2, default=str), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="my-volunteering-data.json"'
    return resp


@login_required
def delete_account(request):
    user = request.user
    if user.is_platform_admin:
        messages.error(request, "Administrator accounts can't be deleted here.")
        return redirect("profile")
    if request.method == "POST":
        if request.POST.get("confirm_email", "").strip().lower() != user.email:
            messages.error(request, "Type your email address exactly to confirm.")
            return redirect("delete_account")
        # Release any places first so organisations are told and others can sign up.
        for reg in user.registrations.filter(status__in=Registration.ACTIVE):
            services.cancel_registration(reg, user, "Volunteer deleted their account")
        if user.is_org and hasattr(user, "organisation"):
            for opp in user.organisation.opportunities.exclude(status__in=["cancelled", "completed", "expired"]):
                services.cancel_opportunity(opp, user, "The organisation closed its account")
        audit(user, "account.deleted", user, email_domain=user.email.split("@")[-1])
        logout(request)
        user.delete()
        messages.success(request, "Your account and personal information have been deleted. Ngā mihi for being part of the community.")
        return redirect("home")
    return render(request, "account/delete.html")
