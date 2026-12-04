from datetime import date, timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from ai import listing
from opportunities.models import Category, Opportunity

from .factories import make_org


def next_saturday():
    today = timezone.localdate()
    return today + timedelta(days=(5 - today.weekday()) % 7)


@override_settings(GEMINI_API_KEY="")
class ListingWriterTests(TestCase):
    """The AI listing writer only pre-fills the form; the organisation reviews and saves."""

    def setUp(self):
        self.org = make_org()
        self.client.force_login(self.org.owner)

    def test_offline_draft_prefills_form_without_saving(self):
        r = self.client.post("/org/opportunities/draft/", {"note": "need 6 people sat 9am-12pm to plant trees at Newtown, bring gloves"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Opportunity.objects.count(), 0)  # nothing saved
        self.assertContains(r, "Here's your draft")
        self.assertContains(r, 'value="6"')  # volunteers needed
        self.assertContains(r, next_saturday().isoformat())
        self.assertContains(r, 'value="09:00"')
        self.assertContains(r, "Gloves")
        self.assertContains(r, 'value="Newtown"')
        self.assertContains(r, 'action="/org/opportunities/new/"')  # Save goes through the normal, validated create view

    def test_short_note_is_rejected(self):
        r = self.client.post("/org/opportunities/draft/", {"note": "help"})
        self.assertRedirects(r, "/org/opportunities/new/", fetch_redirect_response=False)

    def test_only_organisations_can_draft(self):
        self.client.logout()
        r = self.client.post("/org/opportunities/draft/", {"note": "need 6 people sat to plant trees"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("Here's your draft", r.content.decode())

    def test_validation_drops_unsafe_model_output(self):
        today = date(2026, 12, 4)
        raw = listing.ListingDraft(
            title="x" * 500, category="not-a-category", min_age=200,
            shifts=[listing.ShiftDraft(date="2020-01-01", start_time="14:00", end_time="10:00", volunteers=9999),
                    listing.ShiftDraft(date="2026-12-05", start_time="09:00", end_time="12:00", volunteers=6)],
        )
        values, shifts, to_check = listing.validate(raw, today, {c.slug: c for c in Category.objects.all()})
        self.assertEqual(len(values["title"]), 140)
        self.assertIsNone(values["category"])
        self.assertIsNone(values["min_age"])
        self.assertEqual(shifts[0], {"date": date(2026, 12, 5), "start": timezone.datetime(2026, 1, 1, 9).time(),
                                     "end": timezone.datetime(2026, 1, 1, 12).time(), "required_volunteers": 6})
        self.assertEqual(shifts[1], {"date": None, "start": timezone.datetime(2026, 1, 1, 14).time(), "end": None, "required_volunteers": None})
        self.assertIn("Choose a category", to_check)

    @override_settings(GEMINI_API_KEY="test-key")
    def test_gemini_failure_falls_back_to_offline(self):
        with mock.patch.object(listing, "_gemini_draft", side_effect=RuntimeError("quota")):
            result = listing.draft("need 6 people sat to plant trees at Newtown", self.org)
        self.assertEqual(result.engine, "offline")
        self.assertEqual(result.shifts[0]["required_volunteers"], 6)
