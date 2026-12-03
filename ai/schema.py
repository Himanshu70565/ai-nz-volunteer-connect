"""The structured search criteria Gemini must return, and strict validation of it."""
from datetime import date, datetime, time, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field


class LocationCriteria(BaseModel):
    city: Optional[str] = Field(None, description="Town, city or suburb in New Zealand, as the user wrote it")
    use_my_location: bool = Field(False, description="True if the user said 'near me' or similar")


class SearchCriteria(BaseModel):
    date_from: Optional[str] = Field(None, description="YYYY-MM-DD, first acceptable date (NZ time)")
    date_to: Optional[str] = Field(None, description="YYYY-MM-DD, last acceptable date (NZ time)")
    start_time: Optional[str] = Field(None, description="HH:MM 24h, earliest the user can start")
    end_time: Optional[str] = Field(None, description="HH:MM 24h, time the user must be finished by")
    weekdays: list[int] = Field(default_factory=list, description="Allowed days, 0=Monday … 6=Sunday. Empty = any day")
    location: LocationCriteria = Field(default_factory=LocationCriteria)
    radius_km: Optional[float] = Field(None, description="Maximum distance in km, if the user gave one")
    categories: list[str] = Field(default_factory=list, description="Category slugs from the allowed list only")
    skills: list[str] = Field(default_factory=list, description="Skills the user wants to use, short phrases")
    keywords: list[str] = Field(default_factory=list, description="Other specific words worth matching, e.g. 'beach', 'kids'")
    experience_level: Literal["any", "none"] = Field("any", description="'none' if they want roles needing no experience")
    outdoor: Optional[bool] = Field(None, description="True = prefers outdoor, False = prefers indoor, null = no preference")
    follow_up_question: Optional[str] = Field(None, description="One short question ONLY if something essential is missing")
    summary: str = Field("", description="One friendly sentence restating what you understood, e.g. 'Saturday morning, animal welfare, near Lower Hutt'")


def _parse_date(s, today):
    try:
        d = date.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return d if today - timedelta(days=1) <= d <= today + timedelta(days=366) else None


def _parse_time(s):
    try:
        return time.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def validate(c: SearchCriteria, today: date, known_categories: set[str]) -> SearchCriteria:
    """Drop anything malformed or out of range rather than trusting the model."""
    df, dt = _parse_date(c.date_from, today), _parse_date(c.date_to, today)
    if df and dt and dt < df:
        df, dt = dt, df
    if df and not dt:
        dt = df if c.date_from and c.date_to else None
    c.date_from, c.date_to = (df.isoformat() if df else None), (dt.isoformat() if dt else None)
    st, et = _parse_time(c.start_time), _parse_time(c.end_time)
    if st and et and et <= st:
        et = None
    c.start_time, c.end_time = (st.strftime("%H:%M") if st else None), (et.strftime("%H:%M") if et else None)
    c.weekdays = sorted({d for d in c.weekdays if isinstance(d, int) and 0 <= d <= 6})
    c.radius_km = min(max(c.radius_km, 1.0), 300.0) if c.radius_km else None
    c.categories = [s for s in dict.fromkeys(c.categories) if s in known_categories][:5]
    c.skills = [s.strip()[:40] for s in c.skills if s and s.strip()][:5]
    c.keywords = [k.strip()[:30] for k in c.keywords if k and k.strip()][:5]
    if c.location.city:
        c.location.city = c.location.city.strip()[:80]
    c.follow_up_question = (c.follow_up_question or "").strip()[:200] or None
    c.summary = (c.summary or "").strip()[:200]
    return c


def is_empty(c: SearchCriteria):
    return not any([c.date_from, c.date_to, c.start_time, c.weekdays, c.location.city, c.location.use_my_location,
                    c.categories, c.skills, c.keywords, c.experience_level == "none", c.outdoor is not None])


def now_nz():
    from django.utils import timezone
    return timezone.localtime()


__all__ = ["SearchCriteria", "LocationCriteria", "validate", "is_empty", "now_nz", "datetime"]
