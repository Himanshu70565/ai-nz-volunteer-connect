"""JSON API (section 19). Session-authenticated; writes need the CSRF token.

Every endpoint validates input and checks ownership: volunteers only see and
change their own registrations; organisations only their own opportunities.
"""
import json
from functools import wraps

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.forms import VolunteerProfileForm
from accounts.models import VolunteerProfile
from opportunities import services
from opportunities.forms import FilterForm
from opportunities.models import Category, Opportunity, Registration, Shift
from opportunities.search import search
from organisations.forms import OpportunityForm, OrganisationForm
from organisations.models import Organisation


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return None


def api_auth(role=None):
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            u = request.user
            if not u.is_authenticated:
                return JsonResponse({"error": "Please sign in."}, status=401)
            if role == "volunteer" and not u.is_volunteer:
                return JsonResponse({"error": "Volunteer accounts only."}, status=403)
            if role == "organisation" and not u.is_org:
                return JsonResponse({"error": "Organisation accounts only."}, status=403)
            return view(request, *args, **kwargs)
        return wrapper
    return deco


def _iso(dt):
    return timezone.localtime(dt).isoformat() if dt else None


def shift_json(s):
    return {"id": s.pk, "start": _iso(s.start_datetime), "end": _iso(s.end_datetime), "required_volunteers": s.required_volunteers,
            "confirmed_volunteers": s.confirmed_count, "available_positions": s.available, "status": s.status}


def opportunity_json(o, detail=False):
    data = {
        "id": o.pk, "title": o.title, "summary": o.summary, "url": o.get_absolute_url(), "status": o.status,
        "organisation": {"id": o.organisation_id, "name": o.organisation.name},
        "category": {"slug": o.category.slug, "name": o.category.name},
        "city": o.city, "suburb": o.suburb, "region": o.region, "latitude": o.latitude, "longitude": o.longitude,
        "start": _iso(o.start_datetime), "end": _iso(o.end_datetime),
        "required_volunteers": o.required_volunteers, "confirmed_volunteers": o.confirmed_volunteers,
        "available_positions": o.available_positions, "skills": o.required_skills, "experience_level": o.experience_level,
    }
    if getattr(o, "distance_km", None) is not None:
        data["distance_km"] = round(o.distance_km, 1)
    if detail:
        data |= {"description": o.description, "responsibilities": o.responsibility_list, "address": o.address,
                 "shifts": [shift_json(s) for s in o.shifts.all() if s.status != Shift.CANCELLED],
                 "requirements": {"min_age": o.min_age, "training_provided": o.training_provided, "own_transport_required": o.own_transport_required,
                                  "expenses_reimbursed": o.expenses_reimbursed, "police_vetting_required": o.police_vetting_required,
                                  "references_required": o.references_required},
                 "contact": {"name": o.contact_name, "email": o.contact_email}}
    return data


def registration_json(r):
    return {"id": r.pk, "status": r.status, "opportunity": {"id": r.opportunity_id, "title": r.opportunity.title},
            "shift": shift_json(r.shift), "confirmed_at": _iso(r.confirmed_at), "cancelled_at": _iso(r.cancelled_at)}


# --- Public -------------------------------------------------------------------

@require_http_methods(["GET"])
def opportunities(request):
    form = FilterForm(request.GET)
    form.is_valid()
    params = form.to_params(fallback_location=request.session.get("location"))
    qs = search(params)
    try:
        limit = max(1, min(int(request.GET.get("limit", 20)), 100))
        offset = max(0, int(request.GET.get("offset", 0)))
    except ValueError:
        return JsonResponse({"error": "limit/offset must be numbers"}, status=400)
    return JsonResponse({"count": qs.count(), "results": [opportunity_json(o) for o in qs[offset:offset + limit]]})


@require_http_methods(["GET"])
def opportunity_detail(request, pk):
    o = get_object_or_404(Opportunity.objects.public().select_related("organisation", "category").prefetch_related("shifts"), pk=pk)
    return JsonResponse(opportunity_json(o, detail=True))


@require_http_methods(["GET"])
def categories(request):
    return JsonResponse({"results": [{"slug": c.slug, "name": c.name, "icon": c.icon} for c in Category.objects.filter(active=True)]})


# --- Profile & volunteer ------------------------------------------------------

@api_auth()
@require_http_methods(["GET", "PUT"])
def profile(request):
    u = request.user
    if u.is_org:
        return JsonResponse({"error": "Use /api/organisations/me"}, status=400)
    prof, _ = VolunteerProfile.objects.get_or_create(user=u, defaults={"full_name": u.display_name})
    if request.method == "PUT":
        body = _json(request)
        if body is None:
            return JsonResponse({"error": "Invalid JSON"}, status=400)
        data = {f: getattr(prof, f) for f in VolunteerProfileForm.Meta.fields if f != "profile_image"} | body
        data = {f"p-{k}": (", ".join(v) if isinstance(v, list) and k != "interests" else v) for k, v in data.items()}
        form = VolunteerProfileForm(data, instance=prof, prefix="p")
        if not form.is_valid():
            return JsonResponse({"errors": form.errors}, status=400)
        prof = form.save()
    return JsonResponse({"email": u.email, "full_name": prof.full_name, "phone": prof.phone, "city": prof.city, "suburb": prof.suburb,
                         "skills": prof.skills, "interests": prof.interests, "languages": prof.languages, "availability": prof.availability})


@api_auth("volunteer")
@require_http_methods(["GET"])
def volunteer_registrations(request):
    regs = request.user.registrations.select_related("opportunity", "shift")
    return JsonResponse({"results": [registration_json(r) for r in regs]})


@api_auth("volunteer")
@require_http_methods(["GET"])
def volunteer_dashboard(request):
    now = timezone.now()
    regs = list(request.user.registrations.select_related("opportunity", "shift"))
    attended = [r for r in regs if r.status == Registration.ATTENDED]
    return JsonResponse({
        "upcoming": [registration_json(r) for r in regs if r.status == Registration.CONFIRMED and r.shift.end_datetime > now],
        "pending": [registration_json(r) for r in regs if r.status == Registration.PENDING],
        "impact": {"hours": round(sum(r.shift.hours for r in attended), 1), "events": len(attended),
                   "organisations": len({r.opportunity.organisation_id for r in attended})},
    })


@api_auth("volunteer")
@require_http_methods(["POST"])
def register(request, pk):
    body = _json(request)
    if body is None:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    opp = get_object_or_404(Opportunity, pk=pk)
    shifts = opp.shifts.filter(start_datetime__gt=timezone.now()).exclude(status=Shift.CANCELLED)
    shift = shifts.filter(pk=body.get("shift_id")).first() if body.get("shift_id") else (shifts.first() if shifts.count() == 1 else None)
    if not shift:
        return JsonResponse({"error": "Choose a shift_id for this opportunity."}, status=400)
    if not request.user.email_verified:
        return JsonResponse({"error": "Please confirm your email address first."}, status=403)
    try:
        reg = services.register(request.user, shift, note=str(body.get("note", ""))[:1000], share_phone=bool(body.get("share_phone")),
                                acknowledged=bool(body.get("acknowledged")))
    except services.RegistrationError as e:
        status = {"duplicate": 409, "full": 409, "closed": 409, "forbidden": 403}.get(e.code, 400)
        return JsonResponse({"error": e.message, "code": e.code}, status=status)
    shift.refresh_from_db()
    return JsonResponse({"registration": registration_json(reg), "available_positions": shift.available}, status=201)


@api_auth()
@require_http_methods(["POST"])
def cancel_registration(request, pk):
    reg = get_object_or_404(Registration.objects.select_related("opportunity", "shift"), pk=pk, volunteer=request.user)
    body = _json(request) or {}
    reg, changed = services.cancel_registration(reg, request.user, str(body.get("reason", ""))[:300])
    reg.shift.refresh_from_db()
    return JsonResponse({"registration": registration_json(reg), "changed": changed, "available_positions": reg.shift.available})


# --- Organisations ------------------------------------------------------------

def _org_payload(org):
    return {"id": org.pk, "name": org.name, "verification_status": org.verification_status, "city": org.city, "website": org.website,
            "contact_person": org.contact_person, "contact_email": org.contact_email, "description": org.description}


@api_auth("organisation")
@require_http_methods(["POST"])
def organisations_create(request):
    if hasattr(request.user, "organisation"):
        return JsonResponse({"error": "This account already has an organisation."}, status=409)
    form = OrganisationForm(_json(request) or {})
    if not form.is_valid():
        return JsonResponse({"errors": form.errors}, status=400)
    org = form.save(commit=False)
    org.owner = request.user
    org.save()
    return JsonResponse(_org_payload(org), status=201)


@api_auth("organisation")
@require_http_methods(["GET", "PUT"])
def organisations_me(request):
    org = get_object_or_404(Organisation, owner=request.user)
    if request.method == "PUT":
        data = {f: getattr(org, f) for f in OrganisationForm.Meta.fields if f != "logo"} | (_json(request) or {})
        form = OrganisationForm(data, instance=org)
        if not form.is_valid():
            return JsonResponse({"errors": form.errors}, status=400)
        org = form.save()  # verification_status isn't a form field, so it can't be self-set
    return JsonResponse(_org_payload(org))


@api_auth("organisation")
@require_http_methods(["GET", "POST"])
def org_opportunities(request):
    org = get_object_or_404(Organisation, owner=request.user)
    if request.method == "POST":
        return _save_opportunity_api(request, org, None)
    qs = org.opportunities.select_related("organisation", "category").prefetch_related("shifts")
    return JsonResponse({"results": [opportunity_json(o) for o in qs]})


@api_auth("organisation")
@require_http_methods(["PUT"])
def org_opportunity_update(request, pk):
    org = get_object_or_404(Organisation, owner=request.user)
    opp = get_object_or_404(Opportunity, pk=pk, organisation=org)
    return _save_opportunity_api(request, org, opp)


def _save_opportunity_api(request, org, opp):
    """Accepts opportunity fields plus "shifts": [{"start": ISO, "end": ISO, "required_volunteers": n}] (create only)
    and "publish": true. Category may be given as a slug."""
    from django.db import transaction
    from django.utils.dateparse import parse_datetime

    body = _json(request)
    if body is None:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    if opp and opp.status in (Opportunity.CANCELLED, Opportunity.COMPLETED, Opportunity.EXPIRED):
        return JsonResponse({"error": "This opportunity can no longer be edited."}, status=409)
    base = {f: getattr(opp, f if f != "category" else "category_id") for f in OpportunityForm.Meta.fields if f != "image"} if opp else {}
    data = base | {k: v for k, v in body.items() if k not in ("shifts", "publish")}
    if isinstance(data.get("category"), str) and not str(data["category"]).isdigit():
        cat = Category.objects.filter(slug=data["category"]).first()
        data["category"] = cat.pk if cat else None
    if isinstance(data.get("required_skills"), list):
        data["required_skills"] = ", ".join(data["required_skills"])
    form = OpportunityForm(data, instance=opp or Opportunity(organisation=org), organisation=org)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors}, status=400)
    shifts = []
    for s in body.get("shifts", []) if not opp else []:
        start, end = parse_datetime(str(s.get("start", ""))), parse_datetime(str(s.get("end", "")))
        try:
            req = int(s.get("required_volunteers", 0))
        except (TypeError, ValueError):
            req = 0
        if not (start and end and end > start and start > timezone.now() and 1 <= req <= 500):
            return JsonResponse({"error": "Each shift needs a future start, a later end and 1–500 required_volunteers."}, status=400)
        tz = timezone.get_current_timezone()
        shifts.append((start if timezone.is_aware(start) else start.replace(tzinfo=tz), end if timezone.is_aware(end) else end.replace(tzinfo=tz), req))
    if not opp and not shifts:
        return JsonResponse({"error": "Add at least one shift."}, status=400)
    with transaction.atomic():
        saved = form.save()
        for start, end, req in shifts:
            Shift.objects.create(opportunity=saved, start_datetime=start, end_datetime=end, required_volunteers=req)
        services.refresh_dates(saved)
    if body.get("publish"):
        try:
            services.publish(saved, request.user)
        except services.NotAllowed as e:
            return JsonResponse({"opportunity": opportunity_json(saved), "warning": e.message}, status=201 if not opp else 200)
    saved.refresh_from_db()
    return JsonResponse({"opportunity": opportunity_json(saved, detail=True)}, status=201 if not opp else 200)


@api_auth("organisation")
@require_http_methods(["GET"])
def org_opportunity_volunteers(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, organisation__owner=request.user)
    out = []
    for r in opp.registrations.exclude(status__in=[Registration.CANCELLED, Registration.REJECTED]).select_related("volunteer__volunteer_profile", "shift"):
        p = getattr(r.volunteer, "volunteer_profile", None)
        out.append({"registration_id": r.pk, "name": r.volunteer.display_name, "email": r.volunteer.email,
                    "phone": p.phone if (p and r.share_phone) else None, "skills": p.skills if p else [],
                    "status": r.status, "shift": shift_json(r.shift), "registered_at": _iso(r.created_at)})
    return JsonResponse({"results": out, "required_volunteers": opp.required_volunteers, "available_positions": opp.available_positions})


# --- Notifications ------------------------------------------------------------

@api_auth()
@require_http_methods(["GET"])
def notifications(request):
    items = request.user.notifications.all()[:50]
    return JsonResponse({"results": [{"id": n.pk, "type": n.type, "title": n.title, "message": n.message, "link": n.link,
                                      "read": n.read_at is not None, "created_at": _iso(n.created_at)} for n in items]})


@api_auth()
@require_http_methods(["POST"])
def notifications_read(request):
    body = _json(request) or {}
    qs = request.user.notifications.filter(read_at__isnull=True)
    if body.get("ids"):
        qs = qs.filter(pk__in=[i for i in body["ids"] if isinstance(i, int)])
    return JsonResponse({"marked": qs.update(read_at=timezone.now())})
