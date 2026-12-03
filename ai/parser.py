"""Rule-based interpreter used when Gemini isn't configured or is unavailable.

It understands the common shapes of availability requests well enough for the
platform to stay useful offline. It returns a *delta*: only what this message
says, which is merged onto the conversation's previous criteria.
"""
import re
from datetime import date, timedelta

from core import nz_places

from .schema import LocationCriteria, SearchCriteria

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
SKILL_WORDS = ["software", "web development", "website", "web", "coding", "design", "graphic design", "marketing", "social media",
               "accounting", "finance", "photography", "video", "driving", "cooking", "first aid", "teaching", "tutoring",
               "carpentry", "gardening", "data", "it support", "writing", "translation", "admin", "event management", "coaching"]
TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", re.I)
RANGE_RE = re.compile(r"(?:from\s+)?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*(?:-|–|to|until|till)\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", re.I)


def _to_time(token, hint_pm=None):
    m = TIME_RE.fullmatch(token.strip().lower().replace(".", ""))
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if h > 23 or mi > 59:
        return None
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    elif not ap and hint_pm and h < 12:
        h += 12
    elif not ap and 1 <= h <= 6:
        h += 12  # "1 to 4" means afternoon
    return f"{h:02d}:{mi:02d}"


def _next_weekday(today, wd, include_today=True):
    delta = (wd - today.weekday()) % 7
    if delta == 0 and not include_today:
        delta = 7
    return today + timedelta(days=delta)


def parse(text: str, today: date, categories: list) -> SearchCriteria:
    t = " " + text.lower().strip() + " "
    c = SearchCriteria()

    # --- dates ---------------------------------------------------------------
    if "today" in t or "tonight" in t:
        c.date_from = c.date_to = today.isoformat()
    if "tomorrow" in t:
        d = today + timedelta(days=1)
        c.date_from = c.date_to = d.isoformat()
    if re.search(r"\bthis weekend\b|\bon the weekend\b|\bweekend\b(?!s)", t) and "weekends" not in t:
        sat = _next_weekday(today, 5)
        if today.weekday() == 6:
            sat = today - timedelta(days=1)
        c.date_from, c.date_to = max(sat, today).isoformat(), (sat + timedelta(days=1)).isoformat()
    if re.search(r"\bweekends\b|only (?:on )?weekends|weekends only", t):
        c.weekdays = [5, 6]
    if "next week" in t:
        mon = _next_weekday(today, 0, include_today=False)
        c.date_from, c.date_to = mon.isoformat(), (mon + timedelta(days=6)).isoformat()
    elif "this week" in t:
        c.date_from, c.date_to = today.isoformat(), (today + timedelta(days=6 - today.weekday())).isoformat()
    if "weekday" in t or "during the week" in t:
        c.weekdays = [0, 1, 2, 3, 4]
    named = [i for i, d in enumerate(DAYS) if re.search(rf"\b{d}s?\b|\b{d[:3]}\b", t)]
    if named and "weekend" not in t:
        if re.search(rf"\b{DAYS[named[0]]}s\b|every", t):
            c.weekdays = named
        else:
            dates = sorted(_next_weekday(today, wd) for wd in named)
            c.date_from, c.date_to = dates[0].isoformat(), dates[-1].isoformat()
            if len(named) > 1:
                c.weekdays = named
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\b", t) or \
        re.search(r"\b(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m:
        a, b = m.groups()
        day, mon = (int(a), b) if a.isdigit() else (int(b), a)
        month = [x[:3] for x in MONTHS].index(mon[:3]) + 1
        try:
            d = date(today.year, month, day)
            if d < today:
                d = date(today.year + 1, month, day)
            c.date_from = c.date_to = d.isoformat()
        except ValueError:
            pass
    m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", t)
    if m:
        c.date_from = c.date_to = m.group(1)

    # --- times ---------------------------------------------------------------
    m = RANGE_RE.search(t)
    if m:
        end_pm = "pm" in m.group(2).lower()
        start = _to_time(m.group(1), hint_pm=end_pm and not re.search(r"am", m.group(1), re.I) and int(re.match(r"\d+", m.group(1)).group()) < int(re.match(r"\d+", m.group(2)).group()))
        end = _to_time(m.group(2))
        if start and end and end > start:
            c.start_time, c.end_time = start, end
    elif "morning" in t:
        c.start_time, c.end_time = "06:00", "12:30"
    elif "afternoon" in t:
        c.start_time, c.end_time = "12:00", "17:30"
    elif "evening" in t or "after work" in t:
        c.start_time, c.end_time = "17:00", "23:00"

    # --- location ------------------------------------------------------------
    m = re.search(r"within\s+(\d{1,3})\s*(?:km|kilomet)", t)
    if m:
        c.radius_km = float(m.group(1))
    if re.search(r"near me|nearby|close to me|around me|of me|from me|my area|closer|something close", t):
        c.location = LocationCriteria(use_my_location=True)
    place = nz_places.find_in_text(text)
    if place:
        c.location = LocationCriteria(city=place["name"], use_my_location=False)

    # --- what -----------------------------------------------------------------
    for cat in categories:
        words = [w.strip() for w in (cat.keywords or "").split(",") if w.strip()]
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words):
            c.categories.append(cat.slug)
    for s in sorted(SKILL_WORDS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(s)}\b", t) and not any(s in k for k in c.skills):
            c.skills.append(s)
    if c.skills and "technology" not in c.categories and any(s in ("software", "web development", "website", "web", "coding", "data", "it support") for s in c.skills):
        c.categories.append("technology")
    if re.search(r"no (?:previous |prior )?experience|without experience|(?:don'?t|do not|doesn'?t|does not) (?:need|require) (?:any |previous |prior )?experience|beginner|first time", t):
        c.experience_level = "none"
    if re.search(r"\boutdoors?\b|outside", t) and "not outdoor" not in t:
        c.outdoor = True
    if re.search(r"\bindoors?\b|inside", t):
        c.outdoor = False
    return c


def merge(prev: SearchCriteria | None, delta: SearchCriteria, text: str) -> SearchCriteria:
    """Apply a refinement onto the previous search."""
    if prev is None:
        return delta
    t = text.lower()
    fresh_search = re.search(r"\b(instead|start over|new search|actually)\b", t)
    out = SearchCriteria() if fresh_search else prev.model_copy(deep=True)
    for field in ("date_from", "date_to", "start_time", "end_time", "radius_km", "outdoor"):
        v = getattr(delta, field)
        if v is not None:
            setattr(out, field, v)
    if delta.weekdays:
        out.weekdays = delta.weekdays
        if delta.date_from is None and re.search(r"weekend", t):
            out.date_from = out.date_to = None
    if delta.location.city or delta.location.use_my_location:
        out.location = delta.location
    if delta.categories:
        out.categories = delta.categories if (fresh_search or re.search(r"\b(only|just|instead)\b", t)) else list(dict.fromkeys(out.categories + delta.categories))
    if delta.skills:
        out.skills = list(dict.fromkeys(out.skills + delta.skills))
    if delta.experience_level == "none":
        out.experience_level = "none"
    if re.search(r"\bcloser\b|something close", t) and delta.radius_km is None:
        out.radius_km = max(2.0, (out.radius_km or 20) / 2)
    if re.search(r"any (?:day|time)|whenever", t):
        out.date_from = out.date_to = out.start_time = out.end_time = None
        out.weekdays = []
    if re.search(r"any(?:where| location)", t):
        out.location, out.radius_km = LocationCriteria(), None
    return out
