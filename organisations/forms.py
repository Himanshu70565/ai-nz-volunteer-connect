from datetime import datetime, time, timedelta

from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from core.geo import geocode, in_nz
from opportunities.models import Category, Opportunity, Shift

from .models import Organisation


def _check_image(img):
    if img and getattr(img, "size", 0) > 4 * 1024 * 1024:
        raise forms.ValidationError("Please use an image under 4 MB.")
    return img


class OrganisationForm(forms.ModelForm):
    class Meta:
        model = Organisation
        fields = ["name", "organisation_type", "registration_number", "description", "website", "logo", "address", "city",
                  "region", "contact_person", "contact_email", "contact_phone"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}
        help_texts = {"description": "Who you are and the difference you make. Volunteers read this!",
                      "contact_email": "Volunteer sign-up notifications go here"}

    def clean_logo(self):
        return _check_image(self.cleaned_data.get("logo"))

    def save(self, commit=True):
        org = super().save(commit=False)
        loc = geocode(", ".join(p for p in [org.address, org.city] if p)) or geocode(org.city)
        if loc:
            org.latitude, org.longitude = loc["lat"], loc["lng"]
            org.region = org.region or loc.get("region", "")
        if commit:
            org.save()
        return org


class OpportunityForm(forms.ModelForm):
    class Meta:
        model = Opportunity
        fields = [
            "title", "summary", "description", "category", "experience_level",
            "address", "suburb", "city", "region", "latitude", "longitude",
            "contact_name", "contact_email", "contact_phone",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 8, "placeholder": "What's happening and why it matters.\n\nWhat volunteers will do:\n- Welcome other volunteers\n- Hand out gloves and bags\n- Sort what we collect"}),
            "latitude": forms.NumberInput(attrs={"step": "any"}), "longitude": forms.NumberInput(attrs={"step": "any"}),
        }
        help_texts = {"address": "Street address or meeting point. Shown to the public."}

    def __init__(self, *args, organisation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(active=True)
        if organisation and not self.instance.pk:
            self.initial.setdefault("contact_name", organisation.contact_person)
            self.initial.setdefault("contact_email", organisation.contact_email)
            self.initial.setdefault("contact_phone", organisation.contact_phone)
            self.initial.setdefault("city", organisation.city)

    def clean(self):
        d = super().clean()
        lat, lng = d.get("latitude"), d.get("longitude")
        if (lat is None) != (lng is None):
            raise forms.ValidationError("Please give both latitude and longitude, or leave both blank.")
        if lat is not None and not in_nz(lat, lng):
            self.add_error("latitude", "Those coordinates aren't in Aotearoa New Zealand.")
        if lat is None and d.get("city"):
            loc = geocode(", ".join(p for p in [d.get("address"), d.get("suburb"), d.get("city")] if p)) or geocode(
                ", ".join(p for p in [d.get("suburb"), d.get("city")] if p))
            if loc:
                d["latitude"], d["longitude"] = loc["lat"], loc["lng"]
                d["region"] = d.get("region") or loc.get("region", "")
            elif self.instance.pk and not {"address", "suburb", "city"} & set(self.changed_data):
                # Place unchanged but geocoding is unavailable right now: keep the coordinates we had.
                d["latitude"], d["longitude"] = self.instance.latitude, self.instance.longitude
        return d


def _time_label(t):
    return f"{t.hour % 12 or 12}:{t:%M} {'am' if t.hour < 12 else 'pm'}"


# Every 15 minutes from 5am to 11:45pm, shown as "9:30 am" (easier than the browser's clock picker).
TIME_GRID = [time(h, m) for h in range(5, 24) for m in (0, 15, 30, 45)]


def _time_choices(current=None):
    times = set(TIME_GRID) | ({current} if current else set())  # keep an existing off-grid time selectable
    return [("", "Select…")] + [(t.strftime("%H:%M"), _time_label(t)) for t in sorted(times)]


class ShiftForm(forms.ModelForm):
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    start = forms.TimeField(widget=forms.Select(attrs={"data-time": "start"}), label="Start")
    end = forms.TimeField(widget=forms.Select(attrs={"data-time": "end"}), label="End")

    class Meta:
        model = Shift
        fields = ["required_volunteers"]
        labels = {"required_volunteers": "Volunteers needed"}
        widgets = {"required_volunteers": forms.NumberInput(attrs={"min": 1, "max": 500, "placeholder": "e.g. 6"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].widget.attrs["min"] = timezone.localdate().isoformat()
        if self.instance.pk:
            s, e = timezone.localtime(self.instance.start_datetime), timezone.localtime(self.instance.end_datetime)
            self.initial.update(date=s.date(), start=s.time(), end=e.time())
            self.fields["date"].widget.attrs.pop("min")  # past shifts stay editable as they are
            if self.instance.confirmed_count:
                self.fields["required_volunteers"].help_text = f"{self.instance.confirmed_count} already confirmed"
        for name in ("start", "end"):
            current = self.initial.get(name)
            if isinstance(current, time):
                current = current.replace(second=0, microsecond=0)
                self.initial[name] = current.strftime("%H:%M")  # match the option values
            self.fields[name].widget.choices = _time_choices(current if isinstance(current, time) else None)

    def clean(self):
        d = super().clean()
        if self.cleaned_data.get("DELETE") or not all(d.get(k) for k in ("date", "start", "end")):
            return d
        tz = timezone.get_current_timezone()  # Pacific/Auckland
        start = datetime.combine(d["date"], d["start"], tzinfo=tz)
        end = datetime.combine(d["date"], d["end"], tzinfo=tz)
        if end <= start:
            end += timedelta(days=1)  # overnight shift
            if end - start > timedelta(hours=16):
                raise forms.ValidationError("The end time must be after the start time.")
        if not self.instance.pk and start <= timezone.now():
            raise forms.ValidationError("New shifts need to be in the future.")
        req = d.get("required_volunteers") or 0
        if self.instance.pk:
            # Re-read: volunteers may have signed up since this page was loaded.
            confirmed = Shift.objects.filter(pk=self.instance.pk).values_list("confirmed_count", flat=True).first() or 0
            self.instance.confirmed_count = confirmed
            if req < confirmed:
                raise forms.ValidationError(f"{confirmed} volunteers are already confirmed, so you need at least {confirmed} places.")
        d["start_datetime"], d["end_datetime"] = start, end
        return d

    def save(self, commit=True):
        shift = super().save(commit=False)
        shift.start_datetime, shift.end_datetime = self.cleaned_data["start_datetime"], self.cleaned_data["end_datetime"]
        if shift.status != Shift.CANCELLED:
            shift.status = Shift.FULL if shift.confirmed_count >= shift.required_volunteers else Shift.OPEN
        if commit:
            shift.save()
        return shift


class BaseShiftFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        live = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]
        if not live:
            raise forms.ValidationError("Add at least one date and time.")
        for f in self.forms:
            if f.cleaned_data.get("DELETE") and f.instance.pk and f.instance.confirmed_count:
                raise forms.ValidationError("A shift with confirmed volunteers can't be deleted. Cancel the opportunity instead, so they're told.")


ShiftFormSet = inlineformset_factory(Opportunity, Shift, form=ShiftForm, formset=BaseShiftFormSet, extra=1, can_delete=True, max_num=60)
