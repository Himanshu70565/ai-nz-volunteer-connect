"""Opportunities, shifts and registrations.

Capacity lives on `Shift` (a one-time event is an opportunity with one shift):
    available = required_volunteers - confirmed_count
`confirmed_count` is only changed by atomic conditional UPDATEs in
`opportunities.services`, and the database itself refuses to let it go below
zero or above `required_volunteers` (check constraints). A partial unique
index stops the same volunteer holding two active registrations for a shift.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    description = models.CharField(max_length=240, blank=True)
    icon = models.CharField(max_length=8, default="🤝")
    keywords = models.CharField(max_length=300, blank=True, help_text="Comma-separated words that suggest this category")
    active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class OpportunityQuerySet(models.QuerySet):
    def public(self):
        """Published (or full), verified organisation, not yet finished."""
        return self.filter(
            status__in=[Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED],
            organisation__verification_status="verified",
            end_datetime__gt=timezone.now(),
        )


class Opportunity(models.Model):
    DRAFT, PUBLISHED, FULLY_BOOKED, COMPLETED, CANCELLED, EXPIRED = "draft", "published", "fully_booked", "completed", "cancelled", "expired"
    STATUSES = [(DRAFT, "Draft"), (PUBLISHED, "Published"), (FULLY_BOOKED, "Fully booked"), (COMPLETED, "Completed"),
                (CANCELLED, "Cancelled"), (EXPIRED, "Expired")]
    ONE_TIME, SHIFTS = "one_time", "shifts"
    EXPERIENCE = [("none", "No experience needed"), ("some", "Some experience helpful"), ("experienced", "Experience required")]

    organisation = models.ForeignKey("organisations.Organisation", on_delete=models.CASCADE, related_name="opportunities")
    title = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, blank=True)
    summary = models.CharField(max_length=200, help_text="One or two sentences shown on cards")
    description = models.TextField(max_length=6000)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="opportunities")
    responsibilities = models.TextField(max_length=3000, help_text="What volunteers will do, one item per line")
    required_skills = models.JSONField(default=list, blank=True)
    experience_level = models.CharField(max_length=12, choices=EXPERIENCE, default="none")
    kind = models.CharField(max_length=10, choices=[(ONE_TIME, "One-time event"), (SHIFTS, "Multiple dates / shifts")], default=ONE_TIME)

    # Location (any NZ address)
    country = models.CharField(max_length=40, default="New Zealand")
    region = models.CharField(max_length=80, blank=True)
    city = models.CharField(max_length=80)
    suburb = models.CharField(max_length=80, blank=True)
    address = models.CharField(max_length=250)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    is_outdoor = models.BooleanField(default=False)

    # Derived from shifts (kept in sync by services.refresh_dates)
    start_datetime = models.DateTimeField(null=True, blank=True, db_index=True)
    end_datetime = models.DateTimeField(null=True, blank=True, db_index=True)
    registration_deadline = models.DateTimeField(null=True, blank=True)

    # Requirements & safeguarding (declared by the organisation, not verified by the platform)
    min_age = models.PositiveSmallIntegerField(null=True, blank=True)
    physical_requirements = models.CharField(max_length=300, blank=True)
    training_provided = models.BooleanField(default=False)
    own_transport_required = models.BooleanField(default=False)
    expenses_reimbursed = models.BooleanField(default=False)
    police_vetting_required = models.BooleanField(default=False)
    references_required = models.BooleanField(default=False)
    works_with_children_or_vulnerable = models.BooleanField(default=False)
    emergency_contact_required = models.BooleanField(default=False)
    requires_approval = models.BooleanField(default=False, help_text="Review each sign-up before it's confirmed")
    cancellation_notice_hours = models.PositiveSmallIntegerField(default=24, help_text="Please let us know at least this many hours ahead")

    # Practical details
    contact_name = models.CharField(max_length=120)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=30, blank=True)
    image = models.ImageField(upload_to="opportunities/", blank=True)
    accessibility_info = models.CharField(max_length=400, blank=True)
    what_to_bring = models.CharField(max_length=400, blank=True, help_text="Clothing or equipment")
    special_instructions = models.TextField(max_length=1500, blank=True)

    status = models.CharField(max_length=14, choices=STATUSES, default=DRAFT, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = OpportunityQuerySet.as_manager()

    class Meta:
        ordering = ["start_datetime"]
        indexes = [models.Index(fields=["status", "end_datetime"]), models.Index(fields=["city"])]
        verbose_name_plural = "opportunities"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)[:150] or "opportunity"
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("opportunity_detail", args=[self.pk, self.slug])

    # Capacity is always read from the database rows, never a client-side counter.
    @property
    def active_shifts(self):
        return [s for s in self.shifts.all() if s.status != Shift.CANCELLED]

    @property
    def required_volunteers(self):
        return sum(s.required_volunteers for s in self.active_shifts)

    @property
    def confirmed_volunteers(self):
        return sum(s.confirmed_count for s in self.active_shifts)

    @property
    def available_positions(self):
        now = timezone.now()
        return sum(s.available for s in self.active_shifts if s.start_datetime > now)

    @property
    def is_public(self):
        return (self.status in (self.PUBLISHED, self.FULLY_BOOKED) and self.organisation.is_verified
                and self.end_datetime is not None and self.end_datetime > timezone.now())

    @property
    def accepting_signups(self):
        now = timezone.now()
        return (self.status == self.PUBLISHED and self.organisation.is_verified
                and (self.registration_deadline is None or self.registration_deadline > now))

    @property
    def responsibility_list(self):
        return [r.strip(" -•\t") for r in self.responsibilities.splitlines() if r.strip(" -•\t")]

    @property
    def safeguarding_flags(self):
        flags = []
        if self.police_vetting_required:
            flags.append("Police vetting required (the organisation arranges this)")
        if self.references_required:
            flags.append("References required")
        if self.works_with_children_or_vulnerable:
            flags.append("Involves working with children or vulnerable people")
        if self.min_age:
            flags.append(f"Minimum age {self.min_age}")
        return flags


class Shift(models.Model):
    OPEN, FULL, CANCELLED = "open", "full", "cancelled"

    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="shifts")
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    required_volunteers = models.PositiveIntegerField()
    confirmed_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, default=OPEN, choices=[(OPEN, "Open"), (FULL, "Full"), (CANCELLED, "Cancelled")])

    class Meta:
        ordering = ["start_datetime"]
        constraints = [
            models.CheckConstraint(condition=Q(confirmed_count__lte=models.F("required_volunteers")), name="shift_not_overbooked"),
            models.CheckConstraint(condition=Q(required_volunteers__gte=1), name="shift_needs_someone"),
            models.CheckConstraint(condition=Q(end_datetime__gt=models.F("start_datetime")), name="shift_ends_after_start"),
        ]

    def __str__(self):
        return f"{self.opportunity} · {timezone.localtime(self.start_datetime):%a %d %b %H:%M}"

    @property
    def available(self):
        if self.status == self.CANCELLED:
            return 0
        return max(0, self.required_volunteers - self.confirmed_count)

    @property
    def is_past(self):
        return self.start_datetime <= timezone.now()

    @property
    def hours(self):
        return round((self.end_datetime - self.start_datetime).total_seconds() / 3600, 1)


class Registration(models.Model):
    PENDING, CONFIRMED, CANCELLED, REJECTED, ATTENDED, NO_SHOW = "pending", "confirmed", "cancelled", "rejected", "attended", "no_show"
    STATUSES = [(PENDING, "Awaiting confirmation"), (CONFIRMED, "Confirmed"), (CANCELLED, "Cancelled"), (REJECTED, "Not accepted"),
                (ATTENDED, "Attended"), (NO_SHOW, "Didn't attend")]
    ACTIVE = (PENDING, CONFIRMED)

    volunteer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="registrations")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="registrations")
    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="registrations")
    status = models.CharField(max_length=10, choices=STATUSES, db_index=True)
    note_to_organisation = models.TextField(blank=True, max_length=1000)
    share_phone = models.BooleanField(default=False)
    share_emergency_contact = models.BooleanField(default=False)
    acknowledged_conditions = models.BooleanField(default=False)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.CharField(max_length=14, blank=True)  # volunteer | organisation | admin
    cancellation_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["volunteer", "shift"], condition=Q(status__in=["pending", "confirmed"]),
                                    name="one_active_registration_per_shift"),
        ]
        indexes = [models.Index(fields=["volunteer", "status"]), models.Index(fields=["opportunity", "status"])]

    def __str__(self):
        return f"{self.volunteer} → {self.shift} ({self.status})"

    @property
    def is_active(self):
        return self.status in self.ACTIVE
