"""One search engine for the listing page, the API and the AI assistant.

Matching happens at shift level (date, time of day, weekday, free places) and
results are real, public opportunities from PostgreSQL. Distance is calculated
in SQL with the haversine formula.
"""
from dataclasses import dataclass, field
from datetime import date, time

from django.db.models import (ExpressionWrapper, F, IntegerField, OuterRef, Prefetch, Q, Subquery, Sum)
from django.utils import timezone

from core.geo import distance_expression
from core.timefmt import nice_range

from .models import Opportunity, Shift

SORTS = {"soonest": "Soonest first", "nearest": "Nearest first", "available": "Most places available", "recent": "Recently published"}


@dataclass
class SearchParams:
    q: str = ""
    lat: float | None = None
    lng: float | None = None
    place: str = ""
    radius_km: float | None = None
    date_from: date | None = None
    date_to: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    weekdays: list = field(default_factory=list)  # 0=Mon … 6=Sun
    categories: list = field(default_factory=list)  # slugs
    skills: list = field(default_factory=list)
    organisation_id: int | None = None
    has_places: bool = True
    no_experience: bool = False
    outdoor: bool | None = None
    sort: str = "soonest"

    @property
    def has_location(self):
        return self.lat is not None and self.lng is not None


def _shift_filter(p: SearchParams, prefix=""):
    """Q object over Shift fields; `prefix` lets it be used from Opportunity too."""
    f = lambda name: f"{prefix}{name}"  # noqa: E731
    q = Q(**{f("start_datetime__gt"): timezone.now()}) & ~Q(**{f("status"): Shift.CANCELLED})
    if p.date_from:
        q &= Q(**{f("start_datetime__date__gte"): p.date_from})
    if p.date_to:
        q &= Q(**{f("start_datetime__date__lte"): p.date_to})
    # A shift fits your time window if it starts no earlier than you're free and ends by the time you're done.
    if p.time_from:
        q &= Q(**{f("start_datetime__time__gte"): p.time_from})
    if p.time_to:
        q &= Q(**{f("end_datetime__time__lte"): p.time_to}) & Q(**{f("end_datetime__date"): F(f("start_datetime__date"))})
    if p.weekdays:
        # Django week_day: 1=Sunday … 7=Saturday; ours: 0=Monday … 6=Sunday
        q &= Q(**{f("start_datetime__week_day__in"): [((d + 1) % 7) + 1 for d in p.weekdays]})
    if p.has_places:
        q &= Q(**{f("status"): Shift.OPEN}) & Q(**{f("confirmed_count__lt"): F(f("required_volunteers"))})
    return q


def search(p: SearchParams):
    shift_q = _shift_filter(p)
    matching = Shift.objects.filter(shift_q)
    qs = Opportunity.objects.public().filter(pk__in=matching.values("opportunity_id"))
    if p.has_places:
        qs = qs.filter(status=Opportunity.PUBLISHED)
    if p.q:
        for word in p.q.split()[:8]:
            qs = qs.filter(Q(title__icontains=word) | Q(summary__icontains=word) | Q(description__icontains=word)
                           | Q(organisation__name__icontains=word) | Q(city__icontains=word) | Q(suburb__icontains=word)
                           | Q(category__name__icontains=word) | Q(required_skills__icontains=word))
    if p.categories:
        qs = qs.filter(category__slug__in=p.categories)
    if p.skills:
        sq = Q()
        for s in p.skills:
            sq |= Q(required_skills__icontains=s) | Q(description__icontains=s) | Q(title__icontains=s)
        qs = qs.filter(sq)
    if p.organisation_id:
        qs = qs.filter(organisation_id=p.organisation_id)
    if p.no_experience:
        qs = qs.exclude(experience_level="experienced")
    if p.outdoor is not None:
        qs = qs.filter(is_outdoor=p.outdoor)
    if p.has_location:
        qs = qs.annotate(distance_km=distance_expression(p.lat, p.lng))
        if p.radius_km:
            qs = qs.filter(latitude__isnull=False, distance_km__lte=p.radius_km)

    qs = qs.annotate(
        next_start=Subquery(Shift.objects.filter(shift_q, opportunity=OuterRef("pk")).order_by("start_datetime").values("start_datetime")[:1]),
        places_left=Sum(ExpressionWrapper(F("shifts__required_volunteers") - F("shifts__confirmed_count"), output_field=IntegerField()),
                        filter=Q(shifts__start_datetime__gt=timezone.now()) & ~Q(shifts__status=Shift.CANCELLED)),
    )
    order = {"nearest": ["distance_km", "next_start"] if p.has_location else ["next_start"],
             "available": ["-places_left", "next_start"], "recent": ["-published_at"]}.get(p.sort, ["next_start", "pk"])
    qs = qs.order_by(*order)
    return qs.select_related("organisation", "category").prefetch_related(
        "shifts", Prefetch("shifts", queryset=matching.order_by("start_datetime"), to_attr="matching_shifts"))


def explain_match(opp, p: SearchParams, interests=()):
    """Plain-language reasons this opportunity matches, all derived from real data."""
    reasons = []
    shifts = getattr(opp, "matching_shifts", [])
    if shifts and (p.date_from or p.time_from or p.weekdays):
        reasons.append("Fits your time: " + nice_range(shifts[0].start_datetime, shifts[0].end_datetime))
    if p.categories and opp.category.slug in p.categories:
        reasons.append(f"{opp.category.name} is something you're interested in")
    elif interests and opp.category.slug in interests:
        reasons.append(f"Matches your interest in {opp.category.name.lower()}")
    if getattr(opp, "distance_km", None) is not None:
        reasons.append(f"{opp.distance_km:.1f} km from {p.place or 'you'}")
    elif p.place and p.place.lower() in (opp.city.lower(), opp.suburb.lower()):
        reasons.append(f"In {p.place}")
    if p.skills:
        matched = [s for s in p.skills if any(s.lower() in r.lower() for r in opp.required_skills) or s.lower() in opp.description.lower()]
        if matched:
            reasons.append("Uses your skills: " + ", ".join(matched))
    if p.no_experience and opp.experience_level == "none":
        reasons.append("No experience needed")
    if opp.training_provided:
        reasons.append("Training provided")
    left = opp.available_positions
    reasons.append(f"{left} place{'s' if left != 1 else ''} still available" if left else "Fully booked")
    return reasons
