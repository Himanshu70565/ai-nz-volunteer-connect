"""Business rules for opportunities, registrations and capacity.

Every capacity change is a single conditional UPDATE inside a transaction:

    UPDATE shift SET confirmed_count = confirmed_count + 1
     WHERE id = %s AND status = 'open' AND confirmed_count < required_volunteers

PostgreSQL row-locks the shift for the UPDATE, so if two volunteers race for
the last place, the second UPDATE re-checks the condition after the first
commits and matches 0 rows: only one succeeds. The registration row is created
in the same transaction, so a failure (e.g. duplicate) rolls the increment back.
Check constraints in the schema are the last line of defence.

Emails are sent with transaction.on_commit: a registration is never lost
because an email failed, and no email goes out for a rolled-back change.
"""
import logging

from django.db import IntegrityError, transaction
from django.db.models import Case, F, Max, Min, Value, When
from django.utils import timezone

from core.models import audit
from notify import messages

from .models import Opportunity, Registration, Shift


log = logging.getLogger("notify")


def after_commit(fn):
    """Run notifications after the transaction commits. A failure here is logged,
    never raised: the registration is already safely stored."""
    def safe():
        try:
            fn()
        except Exception:  # noqa: BLE001
            log.exception("Post-commit notification failed")
    transaction.on_commit(safe)


class RegistrationError(Exception):
    code = "error"
    message = "Something went wrong."

    def __init__(self, message=None):
        super().__init__(message or self.message)
        self.message = message or self.message


class AlreadyRegistered(RegistrationError):
    code = "duplicate"
    message = "You're already signed up for this one. Thank you!"


class ShiftFull(RegistrationError):
    code = "full"
    message = "Sorry, this opportunity has just become full. Another volunteer took the last place moments ago."


class NotAccepting(RegistrationError):
    code = "closed"
    message = "This opportunity isn't taking sign-ups right now."


class NotAllowed(RegistrationError):
    code = "forbidden"
    message = "You can't do that."


# ---------------------------------------------------------------------------
# Opportunity lifecycle
# ---------------------------------------------------------------------------


def refresh_dates(opp):
    """Dates and type come from the shifts: one date = one-time event, more = multiple dates."""
    live = opp.shifts.exclude(status=Shift.CANCELLED)
    agg = live.aggregate(s=Min("start_datetime"), e=Max("end_datetime"))
    kind = Opportunity.SHIFTS if live.count() > 1 else Opportunity.ONE_TIME
    Opportunity.objects.filter(pk=opp.pk).update(start_datetime=agg["s"], end_datetime=agg["e"], kind=kind)
    opp.start_datetime, opp.end_datetime, opp.kind = agg["s"], agg["e"], kind


def recompute_status(opp):
    """published <-> fully_booked based on real capacity of upcoming shifts."""
    if opp.status not in (Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED):
        return opp.status
    upcoming = opp.shifts.filter(start_datetime__gt=timezone.now()).exclude(status=Shift.CANCELLED)
    has_space = upcoming.filter(confirmed_count__lt=F("required_volunteers")).exists()
    new = Opportunity.PUBLISHED if has_space or not upcoming.exists() else Opportunity.FULLY_BOOKED
    if new != opp.status:
        Opportunity.objects.filter(pk=opp.pk, status__in=[Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED]).update(status=new)
        opp.status = new
    return new


def can_publish(opp):
    org = opp.organisation
    if not org.is_verified:
        return False, "Your organisation needs to be verified before opportunities go live. You can save drafts in the meantime."
    if not org.owner.email_verified:
        return False, "Please confirm your email address first."
    if not opp.shifts.filter(start_datetime__gt=timezone.now()).exclude(status=Shift.CANCELLED).exists():
        return False, "Add at least one upcoming date before publishing."
    return True, ""


@transaction.atomic
def publish(opp, actor):
    ok, why = can_publish(opp)
    if not ok:
        raise NotAllowed(why)
    opp.status = Opportunity.PUBLISHED
    opp.published_at = opp.published_at or timezone.now()
    opp.save(update_fields=["status", "published_at", "updated_at"])
    recompute_status(opp)
    audit(actor, "opportunity.published", opp)


@transaction.atomic
def unpublish(opp, actor):
    if opp.status in (Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED):
        opp.status = Opportunity.DRAFT
        opp.save(update_fields=["status", "updated_at"])
        audit(actor, "opportunity.unpublished", opp)


def cancel_opportunity(opp, actor, reason=""):
    """Cancel an event: hide it, cancel every active registration, notify them.
    Capacity counters are deliberately left as they were: places on a cancelled
    event must never 'reopen'."""
    with transaction.atomic():
        locked = Opportunity.objects.select_for_update().get(pk=opp.pk)
        if locked.status == Opportunity.CANCELLED:
            return []
        now = timezone.now()
        Opportunity.objects.filter(pk=opp.pk).update(status=Opportunity.CANCELLED, cancelled_at=now, cancellation_reason=reason[:300])
        opp.status, opp.cancelled_at, opp.cancellation_reason = Opportunity.CANCELLED, now, reason[:300]
        opp.shifts.update(status=Shift.CANCELLED)
        affected = list(opp.registrations.filter(status__in=Registration.ACTIVE).select_related("volunteer", "shift"))
        Registration.objects.filter(pk__in=[r.pk for r in affected]).update(
            status=Registration.CANCELLED, cancelled_at=now, cancelled_by="organisation", cancellation_reason="Event cancelled by the organisation")
        audit(actor, "opportunity.cancelled", opp, reason=reason, registrations_cancelled=len(affected))

        def send():
            for r in affected:
                r.refresh_from_db()
                messages.opportunity_cancelled_for_volunteer(r)
        after_commit(send)
    return affected


@transaction.atomic
def complete_opportunity(opp, actor):
    """Organisation marks an event done: confirmed places on past shifts count as attended."""
    now = timezone.now()
    opp.registrations.filter(status=Registration.CONFIRMED, shift__end_datetime__lte=now).update(status=Registration.ATTENDED)
    Opportunity.objects.filter(pk=opp.pk).exclude(status=Opportunity.CANCELLED).update(status=Opportunity.COMPLETED)
    opp.refresh_from_db()
    audit(actor, "opportunity.completed", opp)


def close_past_opportunities():
    """Scheduled: anything whose last shift has ended leaves the active listings."""
    return Opportunity.objects.filter(status__in=[Opportunity.PUBLISHED, Opportunity.FULLY_BOOKED],
                                      end_datetime__lte=timezone.now()).update(status=Opportunity.EXPIRED)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def _take_place(shift_id):
    """Atomically claim one place. Returns True if this request got it."""
    got = Shift.objects.filter(pk=shift_id, status=Shift.OPEN, confirmed_count__lt=F("required_volunteers")).update(
        confirmed_count=F("confirmed_count") + 1,
        status=Case(When(confirmed_count=F("required_volunteers") - 1, then=Value(Shift.FULL)), default=Value(Shift.OPEN)),
    )
    return got == 1


def _release_place(shift_id):
    """Give one place back, unless the shift has been cancelled."""
    return Shift.objects.filter(pk=shift_id, confirmed_count__gt=0).exclude(status=Shift.CANCELLED).update(
        confirmed_count=F("confirmed_count") - 1, status=Value(Shift.OPEN)) == 1


def _check_open(shift, volunteer):
    opp = shift.opportunity
    now = timezone.now()
    if not volunteer.is_volunteer:
        raise NotAllowed("Only volunteer accounts can sign up for opportunities.")
    if shift.status == Shift.FULL or (opp.status == Opportunity.FULLY_BOOKED and shift.status != Shift.CANCELLED):
        raise ShiftFull()
    if not opp.accepting_signups or shift.status == Shift.CANCELLED:
        raise NotAccepting()
    if shift.start_datetime <= now:
        raise NotAccepting("This shift has already started.")
    if opp.registration_deadline and opp.registration_deadline <= now:
        raise NotAccepting("Registrations for this opportunity have closed.")


def register(volunteer, shift, *, note="", share_phone=False, share_emergency_contact=False, acknowledged=False):
    """Sign a volunteer up for a shift. Confirms immediately (taking a place) unless
    the opportunity needs approval, in which case it's pending and takes no place yet."""
    shift = Shift.objects.select_related("opportunity__organisation").get(pk=shift.pk)
    opp = shift.opportunity
    _check_open(shift, volunteer)
    if not acknowledged:
        raise RegistrationError("Please confirm you've read the details and can commit to this time.")
    if Registration.objects.filter(volunteer=volunteer, shift=shift, status__in=Registration.ACTIVE).exists():
        raise AlreadyRegistered()

    approval = opp.requires_approval
    try:
        with transaction.atomic():
            if not approval and not _take_place(shift.pk):
                raise ShiftFull()
            now = timezone.now()
            reg = Registration.objects.create(
                volunteer=volunteer, opportunity=opp, shift=shift,
                status=Registration.PENDING if approval else Registration.CONFIRMED,
                confirmed_at=None if approval else now, note_to_organisation=note[:1000],
                share_phone=share_phone, share_emergency_contact=share_emergency_contact, acknowledged_conditions=True,
            )
            recompute_status(opp)
            audit(volunteer, "registration.pending" if approval else "registration.confirmed", reg, shift=shift.pk)
            after_commit(lambda: _after_signup(reg))
    except IntegrityError:
        # The partial unique index caught a double-submit racing past the check above.
        raise AlreadyRegistered()
    return reg


def _after_signup(reg):
    reg = Registration.objects.select_related("volunteer", "shift", "opportunity__organisation__owner").get(pk=reg.pk)
    if reg.status == Registration.CONFIRMED:
        messages.volunteer_confirmed(reg)
        if reg.shift.status == Shift.FULL:
            messages.org_shift_full(reg.shift)
    else:
        messages.volunteer_pending(reg)
    messages.org_new_volunteer(reg)


def approve(reg, actor):
    """Organisation confirms a pending sign-up: this is when a place is taken."""
    with transaction.atomic():
        current = Registration.objects.select_for_update().select_related("shift", "opportunity").get(pk=reg.pk)
        if current.status != Registration.PENDING:
            return current
        if not _take_place(current.shift_id):
            raise ShiftFull("There are no places left on this shift.")
        current.status, current.confirmed_at = Registration.CONFIRMED, timezone.now()
        current.save(update_fields=["status", "confirmed_at", "updated_at"])
        recompute_status(current.opportunity)
        audit(actor, "registration.approved", current)
        after_commit(lambda: messages.volunteer_confirmed(Registration.objects.get(pk=current.pk)))
    return current


def reject(reg, actor):
    updated = Registration.objects.filter(pk=reg.pk, status=Registration.PENDING).update(status=Registration.REJECTED)
    if updated:
        reg.refresh_from_db()
        audit(actor, "registration.rejected", reg)
        after_commit(lambda: messages.registration_rejected(reg))
    return reg


def cancel_registration(reg, actor, reason=""):
    """Withdraw a registration. Idempotent: repeating it never releases a second place.

    Returns (registration, changed: bool)."""
    by = "volunteer" if actor.pk == reg.volunteer_id else ("admin" if actor.is_platform_admin else "organisation")
    with transaction.atomic():
        current = Registration.objects.select_for_update().select_related("shift", "opportunity").get(pk=reg.pk)
        if current.status not in Registration.ACTIVE:
            return current, False
        if current.opportunity.status == Opportunity.CANCELLED:
            return current, False  # the organisation already cancelled everything; nothing to reopen
        was_confirmed = current.status == Registration.CONFIRMED
        now = timezone.now()
        Registration.objects.filter(pk=current.pk).update(status=Registration.CANCELLED, cancelled_at=now, cancelled_by=by,
                                                         cancellation_reason=reason[:300])
        current.refresh_from_db()
        if was_confirmed:
            _release_place(current.shift_id)
            recompute_status(current.opportunity)
        audit(actor, "registration.cancelled", current, by=by, released_place=was_confirmed,
              hours_before=round((current.shift.start_datetime - now).total_seconds() / 3600, 1))

        def send():
            r = Registration.objects.select_related("volunteer", "shift", "opportunity__organisation__owner").get(pk=current.pk)
            messages.volunteer_cancelled(r)
            if was_confirmed:
                messages.org_volunteer_cancelled(r)
        after_commit(send)
    return current, True


def is_late_cancellation(reg):
    hours = (reg.shift.start_datetime - timezone.now()).total_seconds() / 3600
    return 0 < hours < reg.opportunity.cancellation_notice_hours


def mark_attendance(reg, actor, attended: bool):
    if reg.status in (Registration.CONFIRMED, Registration.ATTENDED, Registration.NO_SHOW) and reg.shift.end_datetime <= timezone.now():
        reg.status = Registration.ATTENDED if attended else Registration.NO_SHOW
        reg.save(update_fields=["status", "updated_at"])
        audit(actor, "registration.attendance", reg, attended=attended)
    return reg


def send_due_reminders(now=None):
    """Scheduled every ~15 minutes. Dedupe keys make repeated runs harmless."""
    from django.conf import settings
    from datetime import timedelta

    now = now or timezone.now()
    sent = 0
    for hours in settings.REMINDER_HOURS:
        window_end = now + timedelta(hours=hours)
        regs = Registration.objects.filter(status=Registration.CONFIRMED, shift__start_datetime__gt=now,
                                           shift__start_datetime__lte=window_end).select_related("volunteer", "shift", "opportunity__organisation")
        for r in regs:
            # Only the tightest applicable reminder, so a late sign-up doesn't get both at once.
            if hours != min(h for h in settings.REMINDER_HOURS if r.shift.start_datetime <= now + timedelta(hours=h)):
                continue
            if messages.reminder(r, hours):
                sent += 1
    return sent
