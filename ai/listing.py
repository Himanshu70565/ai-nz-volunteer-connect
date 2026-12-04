"""AI listing writer: an organisation's rough note → a draft opportunity to review.

Flow: note → Gemini structured output (or the offline parser) → strict
validation → pre-filled form. Nothing is saved or published here; the
organisation checks every field and saves it themselves. The model is told to
leave out anything the note doesn't say rather than make it up, and to list
what the organisation still needs to check.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, time
from typing import Literal, Optional

from django.conf import settings
from pydantic import BaseModel, Field

from core import nz_places
from opportunities.models import Category

from . import gemini, parser
from .schema import _parse_date, _parse_time, now_nz

log = logging.getLogger("ai")
MAX_NOTE = 1500
MAX_SHIFTS = 10


class ShiftDraft(BaseModel):
    date: Optional[str] = Field(None, description="YYYY-MM-DD in NZ time, only if the note gives or implies a date")
    start_time: Optional[str] = Field(None, description="HH:MM 24h, only if the note gives a time")
    end_time: Optional[str] = Field(None, description="HH:MM 24h, only if the note gives a time or a duration from a start time")
    volunteers: Optional[int] = Field(None, description="How many volunteers are needed for this shift")


class ListingDraft(BaseModel):
    title: str = Field("", description="Short, specific, inviting title, max 80 characters, e.g. 'Native Tree Planting at Lyall Bay'")
    summary: str = Field("", description="One or two warm sentences for the listing card, max 190 characters")
    description: str = Field("", description="2–3 short friendly paragraphs: what's happening, why it matters, what the day looks like. Only facts from the note, plus general encouragement.")
    category: Optional[str] = Field(None, description="One category slug from the allowed list")
    responsibilities: list[str] = Field(default_factory=list, description="3–6 short tasks volunteers will do")
    required_skills: list[str] = Field(default_factory=list, description="Only skills the role really needs; empty if anyone can help")
    experience_level: Literal["none", "some", "experienced"] = Field("none")
    is_outdoor: bool = Field(False)
    address: str = Field("", description="Meeting point or address exactly as given in the note; empty if none")
    suburb: str = Field("", description="NZ suburb, if named")
    city: str = Field("", description="NZ town or city; infer from a well-known suburb (e.g. Lyall Bay → Wellington)")
    what_to_bring: str = Field("", description="Clothing or equipment volunteers should bring, if mentioned or obviously needed")
    physical_requirements: str = Field("", description="Physical demands, if the activity clearly involves them")
    min_age: Optional[int] = Field(None, description="Only if the note states an age limit")
    training_provided: bool = Field(False, description="True only if the note says training or a briefing is given")
    shifts: list[ShiftDraft] = Field(default_factory=list, description="One entry per date/time slot")
    to_check: list[str] = Field(default_factory=list, description="Short notes on what the organisation must still fill in or confirm, e.g. 'Add the exact meeting point'")


SYSTEM = """You help small New Zealand charities and community groups turn a rough note into a clear, friendly volunteer listing.
Rules:
- Today is {today} ({weekday}) in Pacific/Auckland. Resolve dates like "sat", "this Saturday", "next Sunday", "14 Dec" to exact YYYY-MM-DD dates. Only future dates.
- Use 24h HH:MM times. Use "half day" or "3 hours" only to derive end_time from a given start_time. If no time is given, leave the times empty.
- category must be ONE slug from: {categories}
- Use New Zealand English and a warm, plain tone. Te reo Māori place names keep their macrons.
- NEVER invent facts: no made-up addresses, phone numbers, emails, prices, partner names, police vetting or age limits. If the note doesn't say, leave the field empty and add a to_check note.
- The organisation is "{org}", based in {org_city}. If the note names no place, leave the location empty and add a to_check note.
- to_check: up to 5 short, specific notes on what's missing or assumed (e.g. "No start time was given", "Confirm gloves are provided or volunteers bring their own")."""


@dataclass
class DraftResult:
    values: dict                                   # Opportunity field values (category as a Category)
    shifts: list = field(default_factory=list)     # [{"date","start","end","required_volunteers"}]
    to_check: list = field(default_factory=list)
    engine: str = "offline"


def _gemini_draft(note, org, now, cats) -> ListingDraft:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    resp = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=f"ORGANISATION'S NOTE:\n{note}",
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM.format(
                today=now.date().isoformat(), weekday=now.strftime("%A"), org=org.name, org_city=org.city or "New Zealand",
                categories=", ".join(f"{c.slug} ({c.name})" for c in cats)),
            response_mime_type="application/json",
            response_schema=ListingDraft,
            temperature=0.4,
        ),
    )
    if isinstance(resp.parsed, ListingDraft):
        return resp.parsed
    return ListingDraft.model_validate(json.loads(resp.text))


PEOPLE_RE = re.compile(r"\b(\d{1,3})\s*(?:people|volunteers?|vols?|helpers?|ppl|pax|hands|persons?)\b", re.I)
BRING_RE = re.compile(r"\bbring(?:\s+(?:your|own|their|a|an))*\s+([^.;\n]+)", re.I)


def _suburb_and_city(place):
    """A built-in place → (suburb, city): a suburb is paired with the nearest city in its region."""
    from core.geo import haversine_km

    kind = next((p[4] for p in nz_places.PLACES if p[0] == place["name"]), "city")
    if kind != "suburb":
        return "", place["name"]
    cities = [p for p in nz_places.PLACES if p[4] == "city" and p[1] == place["region"]]
    if not cities:
        return place["name"], ""
    return place["name"], min(cities, key=lambda p: haversine_km(place["lat"], place["lng"], p[2], p[3]))[0]


def _offline_draft(note, org, now, cats) -> ListingDraft:
    """Rule-based draft so the feature still helps without a Gemini key."""
    c = parser.parse(note, now.date(), cats)
    cat = next((x for x in cats if x.slug in c.categories), None)
    place = nz_places.find_in_text(note)
    d = ListingDraft(category=cat.slug if cat else None, required_skills=c.skills[:5], is_outdoor=bool(c.outdoor),
                     experience_level="none")
    if place:
        d.suburb, d.city = _suburb_and_city(place)
    m = BRING_RE.search(note)
    if m:
        d.what_to_bring = m.group(1).strip()[:200].capitalize()
    where = d.suburb or d.city
    what = cat.name if cat else "Volunteers"
    d.title = f"{what} volunteers needed{f' in {where}' if where else ''}" if cat else f"Volunteers needed{f' in {where}' if where else ''}"
    d.summary = f"{org.name} is looking for volunteers{f' in {where}' if where else ''}. Come and lend a hand!"
    d.description = note.strip()
    n = PEOPLE_RE.search(note)
    if c.date_from or n:
        # Only an explicit range ("10am-1pm") counts; "morning" is a search window, not a shift time.
        explicit = bool(parser.RANGE_RE.search(note))
        d.shifts = [ShiftDraft(date=c.date_from, start_time=c.start_time if explicit else None,
                               end_time=c.end_time if explicit else None, volunteers=int(n.group(1)) if n else None)]
    d.to_check = ["This draft was made by the offline helper: please rewrite the title, summary and description in your own words",
                  "List what volunteers will do"]
    return d


def _clean(s, n):
    return re.sub(r"\s+", " ", (s or "")).strip()[:n]


def validate(d: ListingDraft, today: date, cats: dict) -> tuple[dict, list, list]:
    """Turn a model draft into safe form values; drop anything malformed."""
    values = {
        "title": _clean(d.title, 140),
        "summary": _clean(d.summary, 200),
        "description": (d.description or "").strip()[:6000],
        "category": cats.get(d.category),
        "responsibilities": "\n".join(_clean(r, 200) for r in d.responsibilities[:8] if _clean(r, 200)),
        "required_skills": [_clean(s, 40) for s in d.required_skills[:5] if _clean(s, 40)],
        "experience_level": d.experience_level if d.experience_level in ("none", "some", "experienced") else "none",
        "is_outdoor": bool(d.is_outdoor),
        "address": _clean(d.address, 250),
        "suburb": _clean(d.suburb, 80),
        "city": _clean(d.city, 80),
        "what_to_bring": _clean(d.what_to_bring, 400),
        "physical_requirements": _clean(d.physical_requirements, 300),
        "min_age": d.min_age if isinstance(d.min_age, int) and 5 <= d.min_age <= 99 else None,
        "training_provided": bool(d.training_provided),
    }
    shifts = []
    for s in d.shifts[:MAX_SHIFTS]:
        day = _parse_date(s.date, today)
        day = day if day and day >= today else None
        st, et = _parse_time(s.start_time), _parse_time(s.end_time)
        if st and et and et <= st:
            et = None
        vols = s.volunteers if isinstance(s.volunteers, int) and 1 <= s.volunteers <= 500 else None
        if day or st or vols:
            shifts.append({"date": day, "start": st, "end": et, "required_volunteers": vols})
    shifts.sort(key=lambda s: (s["date"] or date.max, s["start"] or time.min))
    to_check = [_clean(t, 200) for t in d.to_check[:5] if _clean(t, 200)]
    if not values["category"]:
        to_check.append("Choose a category")
    if not values["address"]:
        to_check.append("Add the address or meeting point")
    if not shifts or any(not s["date"] or not s["start"] or not s["end"] for s in shifts):
        to_check.append("Check the date, start and end time")
    return values, shifts, list(dict.fromkeys(to_check))


def draft(note: str, org) -> DraftResult:
    note = (note or "").strip()[:MAX_NOTE]
    now = now_nz()
    cats = list(Category.objects.filter(active=True))
    raw, engine = None, "offline"
    if gemini.configured():
        try:
            raw, engine = _gemini_draft(note, org, now, cats), "gemini"
        except Exception as e:  # quota, network, bad output: fall back, never fail the page
            log.warning("Gemini listing draft failed, using offline helper: %s", e)
    if raw is None:
        raw = _offline_draft(note, org, now, cats)
    values, shifts, to_check = validate(raw, now.date(), {c.slug: c for c in cats})
    return DraftResult(values=values, shifts=shifts, to_check=to_check, engine=engine)
