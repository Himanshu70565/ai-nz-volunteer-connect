"""Natural-language search: interpret → validate → query PostgreSQL → explain.

Flow (as specified):
 1. user message → 2. Gemini (or offline parser) extracts filters →
 3. strict validation → 4. real database search → 5. reasons per result.
Nothing in the results comes from the model.
"""
import logging
from dataclasses import dataclass, field
from datetime import date, time

from core import nz_places
from core.geo import geocode
from core.timefmt import hour12, short_day
from opportunities.models import Category
from opportunities.search import SearchParams, explain_match, search

from . import gemini, parser
from .schema import SearchCriteria, is_empty, now_nz, validate

log = logging.getLogger("ai")
DEFAULT_RADIUS_KM = 25
SESSION_KEY = "ai_search"


@dataclass
class AIResult:
    reply: str
    criteria: SearchCriteria | None
    opportunities: list = field(default_factory=list)
    suggestions: list = field(default_factory=list)  # refinements the user can tap (each is a prompt)
    follow_up: str | None = None
    engine: str = "offline"
    needs_location: bool = False
    chips: list = field(default_factory=list)  # human-readable active filters


def _to_params(c: SearchCriteria, session_location):
    p = SearchParams(sort="soonest")
    if c.date_from:
        p.date_from = date.fromisoformat(c.date_from)
    if c.date_to:
        p.date_to = date.fromisoformat(c.date_to)
    if c.start_time:
        p.time_from = time.fromisoformat(c.start_time)
    if c.end_time:
        p.time_to = time.fromisoformat(c.end_time)
    p.weekdays = c.weekdays
    p.categories = c.categories
    p.skills = c.skills
    p.q = " ".join(c.keywords[:2])
    p.no_experience = c.experience_level == "none"
    p.outdoor = c.outdoor
    loc = None
    if c.location.city:
        loc = nz_places.lookup(c.location.city) or nz_places.find_in_text(c.location.city) or geocode(c.location.city)
    elif c.location.use_my_location and session_location:
        loc = session_location
    if loc:
        p.lat, p.lng, p.place = loc["lat"], loc["lng"], loc.get("name", "")
        p.radius_km = c.radius_km or DEFAULT_RADIUS_KM
        p.sort = "nearest" if c.location.use_my_location or c.radius_km else "soonest"
    return p


def _chips(c: SearchCriteria, p: SearchParams, cats):
    chips = []
    if c.date_from:
        df = date.fromisoformat(c.date_from)
        dt = date.fromisoformat(c.date_to) if c.date_to else df
        chips.append(short_day(df) + (f" – {short_day(dt)}" if dt != df else ""))
    if c.weekdays and not c.date_from:
        chips.append("Weekends" if c.weekdays == [5, 6] else ", ".join(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d] for d in c.weekdays))
    if c.start_time or c.end_time:
        fmt = lambda s: (lambda t: f"{hour12(t)}:{t:%M%p}")(time.fromisoformat(s)).replace(":00", "").lower()  # noqa: E731
        chips.append(f"{fmt(c.start_time) if c.start_time else 'any time'}–{fmt(c.end_time) if c.end_time else 'late'}")
    if p.place:
        chips.append(f"Within {p.radius_km:g} km of {p.place}")
    chips += [cats[s].name for s in c.categories if s in cats]
    chips += [f"Skill: {s}" for s in c.skills]
    if c.experience_level == "none":
        chips.append("No experience needed")
    if c.outdoor is not None:
        chips.append("Outdoors" if c.outdoor else "Indoors")
    return chips


def _no_result_suggestions(c: SearchCriteria, p: SearchParams):
    """Real alternatives only: each suggestion is checked against the database first."""
    out = []

    def count(**changes):
        q = SearchParams(**{**p.__dict__, **changes})
        return search(q).count()

    if (p.time_from or p.time_to) and count(time_from=None, time_to=None):
        out.append(("Try any time of day", "Any time of day is fine"))
    if (p.date_from or p.weekdays) and count(date_from=None, date_to=None, weekdays=[]):
        out.append(("Try other dates", "I'm flexible on dates"))
    if p.radius_km and p.has_location:
        bigger = min(p.radius_km * 3, 150)
        if count(radius_km=bigger):
            out.append((f"Widen to {bigger:g} km", f"Within {bigger:g} km"))
    if p.categories and count(categories=[]):
        out.append(("See other kinds of volunteering", "Show any kind of volunteering"))
    if p.has_location and not out:
        # Which towns DO have matching roles right now?
        towns = {}
        for o in search(SearchParams(**{**p.__dict__, "lat": None, "lng": None, "radius_km": None, "place": ""}))[:50]:
            towns[o.city] = towns.get(o.city, 0) + 1
        for town, n in sorted(towns.items(), key=lambda kv: -kv[1])[:2]:
            out.append((f"{n} in {town}", f"Search in {town} instead"))
    return out[:4]


def run(message: str, state: dict, session_location: dict | None) -> tuple[AIResult, dict]:
    message = (message or "").strip()[:500]
    now = now_nz()
    cats = list(Category.objects.filter(active=True))
    cat_map = {c.slug: c for c in cats}
    previous = SearchCriteria.model_validate(state["criteria"]) if state.get("criteria") else None
    history = state.get("history", [])

    engine = "offline"
    criteria = None
    if gemini.configured():
        try:
            criteria = gemini.interpret(message, previous, history, now, cats)
            engine = "gemini"
        except Exception as e:  # quota, network, malformed output: never fail the search
            log.warning("Gemini unavailable, using offline parser: %s", e)
    if criteria is None:
        criteria = parser.merge(previous, parser.parse(message, now.date(), cats), message)
    criteria = validate(criteria, now.date(), set(cat_map))

    history = (history + [("user", message)])[-10:]
    if is_empty(criteria) and not criteria.follow_up_question:
        criteria.follow_up_question = "Happy to help! When are you free, and roughly where are you? Or tell me what kind of volunteering interests you."
    if criteria.location.use_my_location and not criteria.location.city and not session_location:
        res = AIResult(reply="Sure, I can look near you. Share your location (we only use it for this search) or type a suburb or town.",
                       criteria=criteria, engine=engine, needs_location=True)
        return res, {"criteria": criteria.model_dump(), "history": history + [("assistant", res.reply)]}
    if criteria.follow_up_question and is_empty(criteria):
        res = AIResult(reply=criteria.follow_up_question, criteria=criteria, follow_up=criteria.follow_up_question, engine=engine)
        return res, {"criteria": criteria.model_dump(), "history": history + [("assistant", res.reply)]}

    params = _to_params(criteria, session_location)
    unknown_place = criteria.location.city and not params.has_location
    results = list(search(params)[:12])
    for o in results:
        o.reasons = explain_match(o, params, interests=criteria.categories)

    lead = criteria.summary or ""
    if unknown_place:
        lead += f" I couldn't place “{criteria.location.city}” on the map, so I've searched everywhere."
    if results:
        n = len(results)
        reply = f"{lead} I found {n}{'+' if n == 12 else ''} opportunit{'ies' if n != 1 else 'y'} that match{'es' if n == 1 else ''} your availability and interests."
        suggestions = []
    else:
        reply = f"{lead} We couldn't find a match just yet. Let's try another time or location."
        suggestions = _no_result_suggestions(criteria, params)
        if not suggestions:
            reply += " There aren't any open opportunities like this right now. New ones are added often, so check back soon."
    reply = reply.strip()
    res = AIResult(reply=reply, criteria=criteria, opportunities=results, suggestions=suggestions,
                   follow_up=criteria.follow_up_question, engine=engine, chips=_chips(criteria, params, cat_map))
    return res, {"criteria": criteria.model_dump(), "history": history + [("assistant", reply)]}
