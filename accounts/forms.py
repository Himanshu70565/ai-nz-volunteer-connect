from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from core import nz_places
from core.geo import geocode
from opportunities.models import Category
from organisations.models import Organisation

from .models import User, VolunteerProfile


def split_list(value):
    return [v.strip() for v in (value or "").replace(";", ",").split(",") if v.strip()][:25]


class ListField(forms.CharField):
    """Comma-separated text <-> list."""

    def prepare_value(self, value):
        return ", ".join(value) if isinstance(value, (list, tuple)) else value

    def to_python(self, value):
        return split_list(super().to_python(value))


class EmailLoginForm(AuthenticationForm):
    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}))

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


class _BaseSignup(UserCreationForm):
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    privacy = forms.BooleanField(label="I've read the privacy notice and agree to my information being used as it describes")

    class Meta:
        model = User
        fields = ("email",)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("There's already an account with this email. Try signing in instead.")
        return email


class VolunteerSignupForm(_BaseSignup):
    full_name = forms.CharField(max_length=120, label="Your name")
    city = forms.CharField(max_length=80, required=False, label="Town or city", help_text="Helps us show opportunities near you")
    field_order = ["full_name", "email", "city", "password1", "password2", "privacy"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email = self.cleaned_data["email"]
        user.role = User.VOLUNTEER
        user.save()
        place = nz_places.lookup(self.cleaned_data.get("city"))
        VolunteerProfile.objects.create(user=user, full_name=self.cleaned_data["full_name"],
                                        city=place["name"] if place else self.cleaned_data.get("city", ""),
                                        latitude=place and place["lat"], longitude=place and place["lng"])
        return user


class OrganisationSignupForm(_BaseSignup):
    contact_person = forms.CharField(max_length=120, label="Your name")
    org_name = forms.CharField(max_length=160, label="Organisation name")
    organisation_type = forms.ChoiceField(choices=Organisation.TYPES)
    city = forms.CharField(max_length=80, label="Town or city")
    field_order = ["contact_person", "email", "org_name", "organisation_type", "city", "password1", "password2", "privacy"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email = self.cleaned_data["email"]
        user.role = User.ORGANISATION
        user.first_name = self.cleaned_data["contact_person"].split(" ")[0]
        user.save()
        place = nz_places.lookup(self.cleaned_data["city"])
        Organisation.objects.create(
            owner=user, name=self.cleaned_data["org_name"], organisation_type=self.cleaned_data["organisation_type"],
            description="", city=place["name"] if place else self.cleaned_data["city"], region=place["region"] if place else "",
            latitude=place and place["lat"], longitude=place and place["lng"],
            contact_person=self.cleaned_data["contact_person"], contact_email=user.email,
        )
        return user


class VolunteerProfileForm(forms.ModelForm):
    skills = ListField(required=False, help_text="Comma separated, e.g. first aid, cooking, web development")
    languages = ListField(required=False, help_text="e.g. English, te reo Māori, Hindi")
    interests = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple, label="Causes you care about")

    class Meta:
        model = VolunteerProfile
        fields = ["full_name", "phone", "city", "suburb", "bio", "profile_image", "skills", "interests", "languages",
                  "experience", "availability", "share_phone_with_orgs", "emergency_contact_name", "emergency_contact_phone"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 3}), "experience": forms.Textarea(attrs={"rows": 3})}
        labels = {"bio": "About you (optional)", "availability": "When are you usually free?",
                  "emergency_contact_name": "Emergency contact name", "emergency_contact_phone": "Emergency contact phone"}
        help_texts = {"emergency_contact_name": "Only shared with an organisation if their role requires it and you agree when signing up."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["interests"].choices = [(c.slug, f"{c.icon} {c.name}") for c in Category.objects.filter(active=True)]

    def clean_profile_image(self):
        img = self.cleaned_data.get("profile_image")
        if img and getattr(img, "size", 0) > 3 * 1024 * 1024:
            raise forms.ValidationError("Please use an image under 3 MB.")
        return img

    def save(self, commit=True):
        prof = super().save(commit=False)
        loc = geocode(", ".join(p for p in [prof.suburb, prof.city] if p))
        if loc:
            prof.latitude, prof.longitude = loc["lat"], loc["lng"]
        if commit:
            prof.save()
        return prof


class PreferencesForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["notify_reminders", "notify_updates", "notify_new_volunteers"]
        labels = {"notify_reminders": "Send me reminders before I volunteer",
                  "notify_updates": "Email me if an organisation changes an event I'm part of",
                  "notify_new_volunteers": "Email us when volunteers join or withdraw (organisations)"}
