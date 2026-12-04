from datetime import time, timedelta

from django import forms
from django.utils import timezone

from core import nz_places

from .models import Category
from .search import SORTS, SearchParams

DISTANCES = [("", "Any distance"), ("5", "Within 5 km"), ("10", "Within 10 km"), ("25", "Within 25 km"), ("50", "Within 50 km"), ("100", "Within 100 km")]
TIMES = [("", "Any time"), ("morning", "Morning (before 12pm)"), ("afternoon", "Afternoon (12–5pm)"), ("evening", "Evening (after 5pm)")]
WHEN = [("", "Any day"), ("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days"), ("month", "Next 30 days")]
TIME_WINDOWS = {"morning": (time(5, 0), time(12, 30)), "afternoon": (time(11, 30), time(17, 30)), "evening": (time(16, 30), time(23, 59))}


def when_range(when, today=None):
    """Turns a plain-language "when" choice into a (from, to) date range."""
    today = today or timezone.localdate()
    if when == "today":
        return today, today
    if when == "weekend":  # the coming Sat–Sun (or the rest of it, if it's already the weekend)
        sat = today + timedelta(days=(5 - today.weekday()) % 7) if today.weekday() < 5 else today
        return sat, today + timedelta(days=6 - today.weekday())
    if when == "week":
        return today, today + timedelta(days=6)
    if when == "month":
        return today, today + timedelta(days=30)
    return None, None


class ChipSelect(forms.CheckboxSelectMultiple):
    """Category chips: ignores the empty "All" value so it never fails validation."""
    def value_from_datadict(self, data, files, name):
        return [v for v in super().value_from_datadict(data, files, name) if v]


class FilterForm(forms.Form):
    q = forms.CharField(required=False, label="What", widget=forms.TextInput(attrs={"placeholder": "e.g. planting, food bank, animals"}))
    place = forms.CharField(required=False, label="Where", widget=forms.TextInput(attrs={"placeholder": "Suburb, town or city", "list": "nz-places"}))
    when = forms.ChoiceField(required=False, choices=WHEN, label="When")
    lat = forms.FloatField(required=False, widget=forms.HiddenInput)
    lng = forms.FloatField(required=False, widget=forms.HiddenInput)
    distance = forms.ChoiceField(required=False, choices=DISTANCES, label="Distance")
    date_from = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, label="To", widget=forms.DateInput(attrs={"type": "date"}))
    time = forms.ChoiceField(required=False, choices=TIMES, label="Time of day")
    category = forms.MultipleChoiceField(required=False, label="Cause", widget=ChipSelect)
    organisation = forms.IntegerField(required=False, widget=forms.HiddenInput)
    show_full = forms.BooleanField(required=False, label="Include fully booked")
    no_experience = forms.BooleanField(required=False, label="No experience needed")
    sort = forms.ChoiceField(required=False, choices=list(SORTS.items()), label="Sort by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [(c.slug, f"{c.icon} {c.name}") for c in Category.objects.filter(active=True)]

    def clean(self):
        d = super().clean()
        if d.get("date_from") and d.get("date_to") and d["date_to"] < d["date_from"]:
            d["date_from"], d["date_to"] = d["date_to"], d["date_from"]
        return d

    def to_params(self, fallback_location=None):
        d = self.cleaned_data if self.is_valid() else {}
        p = SearchParams(
            q=(d.get("q") or "").strip()[:100], date_from=d.get("date_from"), date_to=d.get("date_to"),
            categories=d.get("category") or [],
            organisation_id=d.get("organisation"), has_places=not d.get("show_full"), no_experience=bool(d.get("no_experience")),
            sort=d.get("sort") or "soonest",
        )
        if d.get("when"):
            p.date_from, p.date_to = when_range(d["when"])
        if d.get("time") in TIME_WINDOWS:
            p.time_from, p.time_to = TIME_WINDOWS[d["time"]]
        lat, lng, place = d.get("lat"), d.get("lng"), (d.get("place") or "").strip()
        if place and (lat is None or lng is None):
            loc = nz_places.lookup(place) or nz_places.find_in_text(place)
            if not loc:
                from core.geo import geocode
                loc = geocode(place)
            if loc:
                lat, lng, place = loc["lat"], loc["lng"], loc["name"]
            else:
                self.location_not_found = place
        if (lat is None or lng is None) and fallback_location:
            lat, lng, place = fallback_location.get("lat"), fallback_location.get("lng"), place or fallback_location.get("name", "")
        if lat is not None and lng is not None:
            p.lat, p.lng, p.place = lat, lng, place
            if d.get("distance"):
                p.radius_km = float(d["distance"])
        return p


class JoinForm(forms.Form):
    shift = forms.TypedChoiceField(coerce=int, label="Which time works for you?", widget=forms.RadioSelect)
    note = forms.CharField(required=False, max_length=1000, label="Anything the organiser should know? (optional)",
                           widget=forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. I'm bringing a friend who'll sign up separately, or I have a mobility need"}))
    share_phone = forms.BooleanField(required=False, label="Share my phone number with the organiser for this event")
    share_emergency_contact = forms.BooleanField(required=False, label="Share my emergency contact with the organiser")
    conditions = forms.BooleanField(label="I've read the details and conditions above")
    commit = forms.BooleanField(label="I'm committing to this time and will cancel early if my plans change")

    def __init__(self, *args, shifts=(), need_emergency=False, has_emergency=True, **kwargs):
        super().__init__(*args, **kwargs)
        from core.timefmt import nice_range
        self.fields["shift"].choices = [(s.pk, f"{nice_range(s.start_datetime, s.end_datetime)} · {s.available} place{'s' if s.available != 1 else ''} left") for s in shifts]
        if len(shifts) == 1:
            self.fields["shift"].initial = shifts[0].pk
        if not need_emergency:
            del self.fields["share_emergency_contact"]
        else:
            self.fields["share_emergency_contact"].required = True
            self.fields["share_emergency_contact"].label = "Share my emergency contact with the organiser (required for this role)"
            self.need_emergency_contact_missing = not has_emergency
