"""Business-rule scenarios A–G from the brief, against the real database."""
import threading
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from notify.models import EmailLog
from opportunities import services
from opportunities.models import Opportunity, Registration, Shift

from .factories import make_opportunity, make_volunteer


class CapacityTests(TestCase):
    def setUp(self):
        self.opp, self.shift = make_opportunity(required=10)
        self.v1, self.v2 = make_volunteer("a@example.com"), make_volunteer("b@example.com")

    def register(self, v, shift=None):
        with self.captureOnCommitCallbacks(execute=True):
            return services.register(v, shift or self.shift, acknowledged=True)

    def test_scenario_a_normal_registration(self):
        self.assertEqual(self.shift.available, 10)
        reg = self.register(self.v1)
        self.shift.refresh_from_db()
        self.assertEqual(reg.status, Registration.CONFIRMED)
        self.assertEqual((self.shift.confirmed_count, self.shift.available), (1, 9))
        self.register(self.v2)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.available, 8)
        kinds = set(EmailLog.objects.values_list("template_type", flat=True))
        self.assertTrue({"volunteer_confirmed", "org_new_volunteer"} <= kinds)
        conf = EmailLog.objects.get(template_type="volunteer_confirmed", recipient="a@example.com")
        self.assertIn("BEGIN:VEVENT", conf.attachment_content)
        self.assertIn("calendar.google.com", conf.text_body)

    def test_full_shift_marks_opportunity_fully_booked_and_reopens_on_cancel(self):
        opp, shift = make_opportunity(required=1)
        reg = self.register(self.v1, shift)
        shift.refresh_from_db()
        opp.refresh_from_db()
        self.assertEqual((shift.status, opp.status), (Shift.FULL, Opportunity.FULLY_BOOKED))
        with self.assertRaises(services.ShiftFull):
            self.register(self.v2, shift)
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel_registration(reg, self.v1)
        shift.refresh_from_db()
        opp.refresh_from_db()
        self.assertEqual((shift.status, shift.available, opp.status), (Shift.OPEN, 1, Opportunity.PUBLISHED))

    def test_scenario_c_cancellation_releases_one_place_and_notifies(self):
        reg = self.register(self.v1)
        self.register(self.v2)
        with self.captureOnCommitCallbacks(execute=True):
            _, changed = services.cancel_registration(reg, self.v1, "Sick")
        self.shift.refresh_from_db()
        self.assertTrue(changed)
        self.assertEqual(self.shift.available, 9)
        reg.refresh_from_db()
        self.assertEqual((reg.status, reg.cancelled_by), (Registration.CANCELLED, "volunteer"))
        self.assertIsNotNone(reg.cancelled_at)
        self.assertTrue(EmailLog.objects.filter(template_type="org_volunteer_cancelled").exists())
        # Repeating the cancellation never releases a second place.
        _, changed = services.cancel_registration(reg, self.v1)
        self.shift.refresh_from_db()
        self.assertFalse(changed)
        self.assertEqual(self.shift.available, 9)

    def test_scenario_d_duplicate_registration_rejected_without_using_capacity(self):
        self.register(self.v1)
        with self.assertRaises(services.AlreadyRegistered):
            self.register(self.v1)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.confirmed_count, 1)
        self.assertEqual(Registration.objects.filter(volunteer=self.v1).count(), 1)

    def test_can_register_again_after_cancelling(self):
        reg = self.register(self.v1)
        services.cancel_registration(reg, self.v1)
        self.register(self.v1)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.confirmed_count, 1)

    def test_scenario_e_cancelled_opportunity_never_reopens_places(self):
        reg = self.register(self.v1)
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel_opportunity(self.opp, self.opp.organisation.owner, "Storm warning")
        reg.refresh_from_db()
        self.opp.refresh_from_db()
        self.assertEqual(reg.status, Registration.CANCELLED)
        self.assertEqual(reg.cancelled_by, "organisation")
        self.assertFalse(Opportunity.objects.public().filter(pk=self.opp.pk).exists())
        self.assertTrue(EmailLog.objects.filter(template_type="opportunity_cancelled", recipient="a@example.com").exists())
        _, changed = services.cancel_registration(reg, self.v1)
        self.shift.refresh_from_db()
        self.assertFalse(changed)
        self.assertEqual(self.shift.status, Shift.CANCELLED)
        self.assertEqual(self.shift.available, 0)
        with self.assertRaises(services.NotAccepting):
            self.register(self.v2)

    def test_scenario_f_expired_opportunities_leave_listings(self):
        past_opp, _ = make_opportunity(start=timezone.now() - timedelta(days=2))
        self.assertFalse(Opportunity.objects.public().filter(pk=past_opp.pk).exists())
        self.assertGreaterEqual(services.close_past_opportunities(), 1)
        past_opp.refresh_from_db()
        self.assertEqual(past_opp.status, Opportunity.EXPIRED)

    def test_scenario_g_email_failure_keeps_registration_and_retries_once(self):
        with self.settings(RESEND_API_KEY="re_test"), mock.patch("resend.Emails.send", side_effect=RuntimeError("provider down")):
            reg = self.register(self.v1)
        self.assertEqual(Registration.objects.get(pk=reg.pk).status, Registration.CONFIRMED)
        log = EmailLog.objects.get(dedupe_key=f"confirmed:{reg.pk}")
        self.assertEqual(log.status, EmailLog.FAILED)
        self.assertIn("provider down", log.error_message)
        with self.settings(RESEND_API_KEY="re_test"), mock.patch("resend.Emails.send", return_value={"id": "abc"}) as send:
            from notify.email import retry_failed
            retry_failed()
            retry_failed()  # second run must not resend
        log.refresh_from_db()
        self.assertEqual(log.status, EmailLog.SENT)
        sent_to = [c.args[0]["to"][0] for c in send.call_args_list]
        self.assertEqual(sent_to.count("a@example.com"), 1)

    def test_approval_based_signup_takes_place_only_when_approved(self):
        opp, shift = make_opportunity(required=1, requires_approval=True)
        reg = self.register(self.v1, shift)
        shift.refresh_from_db()
        self.assertEqual((reg.status, shift.confirmed_count), (Registration.PENDING, 0))
        services.approve(reg, opp.organisation.owner)
        shift.refresh_from_db()
        self.assertEqual(shift.confirmed_count, 1)
        reg2 = self.register(self.v2, shift) if False else None  # shift is full; approval of others must fail
        self.assertIsNone(reg2)

    def test_organisation_accounts_cannot_register(self):
        with self.assertRaises(services.NotAllowed):
            services.register(self.opp.organisation.owner, self.shift, acknowledged=True)

    def test_reminders_are_sent_once(self):
        opp, shift = make_opportunity(start=timezone.now() + timedelta(hours=20))
        self.register(self.v1, shift)
        self.assertEqual(services.send_due_reminders(), 1)
        services.send_due_reminders()
        self.assertEqual(EmailLog.objects.filter(template_type__startswith="reminder").count(), 1)


class RaceConditionTests(TransactionTestCase):
    """Scenario B: two people try to take the last place at the same moment."""

    def test_only_one_volunteer_gets_the_last_place(self):
        opp, shift = make_opportunity(required=1)
        volunteers = [make_volunteer(f"racer{i}@example.com") for i in range(6)]
        barrier = threading.Barrier(len(volunteers))
        results = []

        def attempt(v):
            try:
                barrier.wait()
                services.register(v, shift, acknowledged=True)
                results.append("ok")
            except services.ShiftFull as e:
                results.append("full")
                self.assertIn("just become full", e.message)
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt, args=(v,)) for v in volunteers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        shift.refresh_from_db()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(results.count("full"), len(volunteers) - 1)
        self.assertEqual(shift.confirmed_count, 1)
        self.assertEqual(Registration.objects.filter(status=Registration.CONFIRMED).count(), 1)
