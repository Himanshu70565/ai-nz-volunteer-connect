from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class EmailUserManager(UserManager):
    def create_user(self, email, password=None, **extra):
        email = self.normalize_email(email).lower()
        extra.setdefault("username", email)
        return super().create_user(extra.pop("username"), email, password, **extra)

    def create_superuser(self, email=None, password=None, **extra):
        email = (email or extra.pop("username", "")).lower()
        extra.setdefault("role", User.ADMIN)
        extra.setdefault("username", email)
        return super().create_superuser(extra.pop("username"), email, password, **extra)


class User(AbstractUser):
    VOLUNTEER, ORGANISATION, ADMIN = "volunteer", "organisation", "admin"
    ROLES = [(VOLUNTEER, "Volunteer"), (ORGANISATION, "Organisation"), (ADMIN, "Administrator")]

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=12, choices=ROLES, default=VOLUNTEER)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # Notification preferences (transactional confirmations are always sent)
    notify_reminders = models.BooleanField(default=True, help_text="Reminder emails before events")
    notify_updates = models.BooleanField(default=True, help_text="Emails when an organisation changes or cancels an event")
    notify_new_volunteers = models.BooleanField(default=True, help_text="Organisations: email when someone joins or withdraws")

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["email"]
    objects = EmailUserManager()

    @property
    def is_volunteer(self):
        return self.role == self.VOLUNTEER

    @property
    def is_org(self):
        return self.role == self.ORGANISATION

    @property
    def is_platform_admin(self):
        return self.role == self.ADMIN or self.is_superuser

    @property
    def email_verified(self):
        return self.email_verified_at is not None

    @property
    def display_name(self):
        prof = getattr(self, "volunteer_profile", None)
        return (prof and prof.full_name) or self.get_full_name() or self.email.split("@")[0]


class VolunteerProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="volunteer_profile")
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    city = models.CharField(max_length=80, blank=True)
    suburb = models.CharField(max_length=80, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    bio = models.TextField(blank=True, max_length=1500)
    profile_image = models.ImageField(upload_to="profiles/", blank=True)
    skills = models.JSONField(default=list, blank=True)
    interests = models.JSONField(default=list, blank=True)  # category slugs
    languages = models.JSONField(default=list, blank=True)
    experience = models.TextField(blank=True, max_length=1500, help_text="Previous volunteering (optional)")
    availability = models.CharField(max_length=200, blank=True, help_text="e.g. weekends, weekday evenings")
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=30, blank=True)
    share_phone_with_orgs = models.BooleanField(default=False, help_text="Let organisations I sign up with see my phone number")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.full_name
