from django.conf import settings
from django.db import models


class Organisation(models.Model):
    PENDING, VERIFIED, REJECTED, SUSPENDED = "pending", "verified", "rejected", "suspended"
    STATUSES = [(PENDING, "Awaiting verification"), (VERIFIED, "Verified"), (REJECTED, "Not approved"), (SUSPENDED, "Suspended")]
    TYPES = [("charity", "Registered charity"), ("community", "Community group"), ("iwi", "Iwi / hapū organisation"),
             ("school", "School or education provider"), ("council", "Council or public body"),
             ("social_enterprise", "Social enterprise"), ("sports", "Sports club"), ("other", "Other not-for-profit")]

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="organisation")
    name = models.CharField(max_length=160)
    description = models.TextField(max_length=4000)
    organisation_type = models.CharField(max_length=20, choices=TYPES, default="community")
    registration_number = models.CharField(max_length=40, blank=True, help_text="Charities Register or NZBN number, if any")
    website = models.URLField(blank=True)
    logo = models.ImageField(upload_to="logos/", blank=True)
    address = models.CharField(max_length=250, blank=True)
    city = models.CharField(max_length=80)
    region = models.CharField(max_length=80, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    contact_person = models.CharField(max_length=120)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=30, blank=True)
    verification_status = models.CharField(max_length=10, choices=STATUSES, default=PENDING, db_index=True)
    verification_note = models.CharField(max_length=300, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @property
    def is_verified(self):
        return self.verification_status == self.VERIFIED

    @property
    def initials(self):
        return "".join(w[0] for w in self.name.split()[:2]).upper()
