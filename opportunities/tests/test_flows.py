"""End-to-end workflows from the acceptance criteria, through real HTTP views."""
import json
from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from ai import parser
from ai.schema import validate
from notify.models import EmailLog
from opportunities.models import Category, Opportunity, Registration, Shift

from .factories import make_opportunity, make_org, make_volunteer


class PublicBrowsingTests(TestCase):
    def setUp(self):
        self.opp, self.shift = make_opportunity(title="Beach Clean-up Volunteer", required=3)
        make_opportunity(title="Hidden Draft", status=Opportunity.DRAFT)
        make_opportunity(title="Unverified Org Role", org=make_org(verified=False))

    def test_visitor_can_browse_without_account(self):
        r = self.client.get("/opportunities/")
        self.assertContains(r, "Beach Clean-up Volunteer")
        self.assertContains(r, "3 places left")
        self.assertNotContains(r, "Hidden Draft")
        self.assertNotContains(r, "Unverified Org Role")
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertContains(self.client.get(self.opp.get_absolute_url()), "Volunteer for this opportunity")

    def test_detail_page_is_simple_with_one_signup_button(self):
        r = self.client.get(self.opp.get_absolute_url())
        self.assertContains(r, "Volunteer for this opportunity", count=1)
        self.assertNotContains(r, "I'm available")  # one date: just the big button, no duplicate per-date button
        for gone in ("Helpful skills", "Special instructions", "of 3 joined", "Expenses aren"):
            self.assertNotContains(r, gone)
        self.assertContains(r, "Map ↗")

    def test_location_search_by_place_and_distance(self):
        make_opportunity(title="Christchurch Planting", city="Christchurch", lat=-43.53, lng=172.63)
        r = self.client.get("/opportunities/", {"place": "Petone", "distance": "25"})
        self.assertContains(r, "Beach Clean-up Volunteer")
        self.assertNotContains(r, "Christchurch Planting")
        self.assertContains(r, " km")

    def test_simple_search_page_with_when_and_cause_chips(self):
        from opportunities.forms import when_range
        r = self.client.get("/opportunities/")
        self.assertContains(r, "All causes")
        self.assertContains(r, 'name="when"')
        self.assertNotContains(r, 'name="skills"')
        self.assertNotContains(r, 'name="date_from"')
        self.assertNotContains(r, "Clear all filters")
        # "All causes" sends an empty value; it must not break the other filters.
        r = self.client.get("/opportunities/", {"category": "", "q": "beach"})
        self.assertContains(r, "Beach Clean-up Volunteer")
        self.assertContains(r, "Clear all filters")
        mon = date(2026, 11, 30)
        self.assertEqual(when_range("weekend", mon), (date(2026, 12, 5), date(2026, 12, 6)))
        self.assertEqual(when_range("weekend", date(2026, 12, 6)), (date(2026, 12, 6), date(2026, 12, 6)))
        self.assertEqual(when_range("week", mon), (mon, date(2026, 12, 6)))

    def test_location_endpoint_rejects_points_outside_nz_and_rounds(self):
        r = self.client.post("/location/", json.dumps({"lat": 51.5, "lng": -0.12}), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/location/", json.dumps({"lat": -41.28654, "lng": 174.77621}), content_type="application/json")
        self.assertEqual(r.json()["lat"], -41.29)
        r = self.client.post("/location/", json.dumps({"place": "Lower Hutt"}), content_type="application/json")
        self.assertTrue(r.json()["ok"])

    def test_signup_click_redirects_to_login_and_returns_to_opportunity(self):
        join = f"/opportunities/{self.opp.pk}/join/"
        r = self.client.get(join)
        self.assertRedirects(r, f"/accounts/login/?next={join}", fetch_redirect_response=False)
        r = self.client.post("/accounts/signup/", {"full_name": "Mere", "email": "Mere@Example.com", "city": "Wellington",
                                                   "password1": "Str0ng-pass-99", "password2": "Str0ng-pass-99", "privacy": "on", "next": join})
        self.assertRedirects(r, join, fetch_redirect_response=False)
        self.assertTrue(EmailLog.objects.filter(template_type="verify_email", recipient="mere@example.com").exists())


class VolunteerFlowTests(TestCase):
    def setUp(self):
        self.opp, self.shift = make_opportunity(required=10)
        self.vol = make_volunteer("aroha@example.com")
        self.client.force_login(self.vol)

    def test_simple_profile_form_saves(self):
        r = self.client.get("/accounts/profile/")
        for gone in ("p-bio", "p-languages", "p-experience", "p-availability", "p-suburb", "p-profile_image"):
            self.assertNotContains(r, f'name="{gone}"')
        cat = Category.objects.first()
        r = self.client.post("/accounts/profile/", {"p-full_name": "Aroha Ngata", "p-city": "Wellington", "p-phone": "021 555 0100",
                                                     "p-interests": [cat.slug], "p-skills": "first aid, cooking", "n-notify_reminders": "on"})
        self.assertRedirects(r, "/accounts/profile/", fetch_redirect_response=False)
        prof = self.vol.volunteer_profile
        prof.refresh_from_db()
        self.assertEqual((prof.full_name, prof.city, prof.skills, prof.interests), ("Aroha Ngata", "Wellington", ["first aid", "cooking"], [cat.slug]))
        self.assertIsNotNone(prof.latitude)  # town is enough to work out distances

    def test_confirm_participation_then_cancel(self):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/opportunities/{self.opp.pk}/join/", {"shift": self.shift.pk, "conditions": "on", "commit": "on"})
        reg = Registration.objects.get(volunteer=self.vol)
        self.assertRedirects(r, f"/me/thank-you/{reg.pk}/", fetch_redirect_response=False)
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.available, 9)
        r = self.client.get(f"/me/thank-you/{reg.pk}/")
        self.assertContains(r, "You're in!")
        self.assertContains(r, "calendar.google.com")
        self.assertContains(r, "no email was sent")  # dev mode: never claims delivery
        self.assertContains(self.client.get(self.opp.get_absolute_url()), "9")
        ics = self.client.get(f"/me/registrations/{reg.pk}/calendar.ics")
        self.assertIn(b"BEGIN:VCALENDAR", ics.content)
        # Duplicate via the UI is refused without using capacity
        self.client.post(f"/opportunities/{self.opp.pk}/join/", {"shift": self.shift.pk, "conditions": "on", "commit": "on"})
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.confirmed_count, 1)
        # Cancel
        self.assertContains(self.client.get(f"/me/registrations/{reg.pk}/cancel/"), "becomes available to another volunteer")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/me/registrations/{reg.pk}/cancel/", {"reason": "Sick"})
        self.client.post(f"/me/registrations/{reg.pk}/cancel/", {"reason": "again"})
        self.shift.refresh_from_db()
        self.assertEqual(self.shift.available, 10)
        self.assertTrue(EmailLog.objects.filter(template_type="org_volunteer_cancelled").exists())

    def test_must_accept_conditions(self):
        r = self.client.post(f"/opportunities/{self.opp.pk}/join/", {"shift": self.shift.pk})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Registration.objects.exists())

    def test_unverified_email_cannot_register(self):
        self.vol.email_verified_at = None
        self.vol.save()
        self.client.post(f"/opportunities/{self.opp.pk}/join/", {"shift": self.shift.pk, "conditions": "on", "commit": "on"})
        self.assertFalse(Registration.objects.exists())

    def test_cannot_touch_someone_elses_registration(self):
        other = make_volunteer("other@example.com")
        from opportunities import services
        reg = services.register(other, self.shift, acknowledged=True)
        self.assertEqual(self.client.post(f"/me/registrations/{reg.pk}/cancel/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/registrations/{reg.pk}/cancel").status_code, 404)

    def test_api_register_and_cancel(self):
        r = self.client.post(f"/api/opportunities/{self.opp.pk}/register", json.dumps({"acknowledged": True}), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["available_positions"], 9)
        r2 = self.client.post(f"/api/opportunities/{self.opp.pk}/register", json.dumps({"acknowledged": True}), content_type="application/json")
        self.assertEqual((r2.status_code, r2.json()["code"]), (409, "duplicate"))
        reg_id = r.json()["registration"]["id"]
        r = self.client.post(f"/api/registrations/{reg_id}/cancel", "{}", content_type="application/json")
        self.assertEqual(r.json()["available_positions"], 10)


class OrganisationFlowTests(TestCase):
    def setUp(self):
        self.org = make_org()
        self.client.force_login(self.org.owner)

    def _post_new(self, **over):
        day = (timezone.localdate() + timedelta(days=5)).isoformat()
        data = {
            "title": "Tree Planting", "summary": "Plant natives.", "description": "Join us.", "category": Category.objects.get(slug="environment").pk,
            "responsibilities": "Dig\nPlant", "required_skills": "", "experience_level": "none", "kind": "one_time",
            "address": "1 Main Road", "suburb": "", "city": "Wellington", "region": "", "cancellation_notice_hours": "24",
            "contact_name": "Aroha", "contact_email": "team@example.org",
            "shifts-TOTAL_FORMS": "1", "shifts-INITIAL_FORMS": "0", "shifts-MIN_NUM_FORMS": "0", "shifts-MAX_NUM_FORMS": "60",
            "shifts-0-date": day, "shifts-0-start": "10:00", "shifts-0-end": "13:00", "shifts-0-required_volunteers": "10",
            "then": "publish",
        } | over
        return self.client.post("/org/opportunities/new/", data)

    def test_create_and_publish_opportunity_with_capacity(self):
        r = self._post_new()
        opp = Opportunity.objects.get(title="Tree Planting")
        self.assertRedirects(r, f"/org/opportunities/{opp.pk}/", fetch_redirect_response=False)
        self.assertEqual(opp.status, Opportunity.PUBLISHED)
        self.assertEqual(opp.required_volunteers, 10)
        self.assertIsNotNone(opp.latitude)  # geocoded from the built-in NZ places
        self.client.logout()
        self.assertContains(self.client.get("/opportunities/"), "Tree Planting")

    def test_type_follows_number_of_dates(self):
        self._post_new()
        self.assertEqual(Opportunity.objects.get(title="Tree Planting").kind, Opportunity.ONE_TIME)
        day2 = (timezone.localdate() + timedelta(days=12)).isoformat()
        self._post_new(title="Weekly Planting", **{"shifts-TOTAL_FORMS": "2", "shifts-1-date": day2, "shifts-1-start": "09:30",
                                                   "shifts-1-end": "11:45", "shifts-1-required_volunteers": "4"})
        opp = Opportunity.objects.get(title="Weekly Planting")
        self.assertEqual((opp.kind, opp.required_volunteers), (Opportunity.SHIFTS, 14))

    def test_shift_times_are_dropdowns_in_nz_format(self):
        r = self.client.get("/org/opportunities/new/")
        self.assertContains(r, '<option value="09:30">9:30 am</option>', html=True)
        self.assertContains(r, '<option value="13:00">1:00 pm</option>', html=True)
        self.assertNotContains(r, 'type="time"')

    def test_simple_profile_form_saves_and_fills_region(self):
        r = self.client.get("/org/profile/")
        for gone in ('name="registration_number"', 'name="logo"', 'name="address"', 'name="region"'):
            self.assertNotContains(r, gone)
        r = self.client.post("/org/profile/", {
            "name": "Coast Care", "organisation_type": "charity", "description": "We look after the coast.", "city": "Petone",
            "website": "", "contact_person": "Aroha", "contact_email": "team@example.org", "contact_phone": "",
            "n-notify_new_volunteers": "on"})
        self.assertRedirects(r, "/org/", fetch_redirect_response=False)
        self.org.refresh_from_db()
        self.assertEqual((self.org.name, self.org.city, self.org.region), ("Coast Care", "Petone", "Wellington"))

    def test_home_page_sends_organisations_to_their_dashboard(self):
        self.assertRedirects(self.client.get("/"), "/org/", fetch_redirect_response=False)
        r = self.client.get("/opportunities/")
        self.assertEqual(r.status_code, 200)  # can still see the public listings
        self.assertNotContains(r, "Our dashboard")  # the logo is the way back, so no duplicate menu item
        self.assertNotContains(r, "My volunteering")
        self.client.logout()
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Become an organisation partner")
        self.assertContains(r, "How it works")

    def test_unverified_org_cannot_publish(self):
        self.org.verification_status = "pending"
        self.org.save()
        self._post_new()
        self.assertEqual(Opportunity.objects.get(title="Tree Planting").status, Opportunity.DRAFT)

    def test_org_sees_only_own_opportunities_and_volunteer_list(self):
        other_opp, shift = make_opportunity()
        self.assertEqual(self.client.get(f"/org/opportunities/{other_opp.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/org/opportunities/{other_opp.pk}/volunteers.csv").status_code, 404)
        self.assertEqual(self.client.get(f"/api/organisations/opportunities/{other_opp.pk}/volunteers").status_code, 404)
        mine, s = make_opportunity(org=self.org)
        from opportunities import services
        services.register(make_volunteer("x@example.com", phone="021 1"), s, acknowledged=True, share_phone=False)
        csv = self.client.get(f"/org/opportunities/{mine.pk}/volunteers.csv").content.decode()
        self.assertIn("x@example.com", csv)
        self.assertNotIn("021 1", csv)  # phone not shared without consent

    def test_cannot_lower_capacity_below_confirmed(self):
        mine, s = make_opportunity(org=self.org, required=2)
        from opportunities import services
        services.register(make_volunteer("a@example.com"), s, acknowledged=True)
        services.register(make_volunteer("b@example.com"), s, acknowledged=True)
        from organisations.forms import ShiftForm
        local = timezone.localtime(s.start_datetime)
        f = ShiftForm({"date": local.date(), "start": local.time(), "end": (local + timedelta(hours=2)).time(), "required_volunteers": 1}, instance=s)
        self.assertFalse(f.is_valid())


class AdminTests(TestCase):
    def test_only_admins_can_verify_and_note_is_required(self):
        org = make_org(verified=False)
        vol = make_volunteer()
        self.client.force_login(vol)
        self.assertEqual(self.client.get("/staff/").status_code, 403)
        admin = User.objects.create_superuser("root@example.com", "pw-Strong-123")
        self.client.force_login(admin)
        self.client.post(f"/staff/organisations/{org.pk}/", {"action": "verify"})
        org.refresh_from_db()
        self.assertFalse(org.is_verified)
        self.client.post(f"/staff/organisations/{org.pk}/", {"action": "verify", "note": "Checked Charities Register CC123"})
        org.refresh_from_db()
        self.assertTrue(org.is_verified)
        self.assertEqual(org.verified_by, admin)


class AISearchTests(TestCase):
    """The offline interpreter, and the end-to-end rule that results come only from the database."""

    def setUp(self):
        self.cats = list(Category.objects.all())
        self.today = date(2026, 12, 3)  # a Thursday

    def parse(self, text):
        return validate(parser.parse(text, self.today, self.cats), self.today, {c.slug for c in self.cats})

    def test_typed_search_posted_from_home_page(self):
        # The home page box posts the words (no ?q= in the URL); this used to be a 500.
        r = self.client.post("/search/", {"q": "I want to help with animals"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "I want to help with animals")

    def test_tomorrow_time_window_and_place(self):
        c = self.parse("I'm available tomorrow from 10 AM to 3 PM. I live in Wellington and can help with community events or environmental activities.")
        self.assertEqual((c.date_from, c.date_to), ("2026-12-04", "2026-12-04"))
        self.assertEqual((c.start_time, c.end_time), ("10:00", "15:00"))
        self.assertEqual(c.location.city, "Wellington")
        self.assertIn("environment", c.categories)
        self.assertIn("events", c.categories)

    def test_weekend_animals_lower_hutt(self):
        c = self.parse("I have free time on Saturday and Sunday. Find animal welfare volunteering opportunities near Lower Hutt.")
        self.assertEqual((c.date_from, c.date_to), ("2026-12-05", "2026-12-06"))
        self.assertEqual(c.location.city, "Lower Hutt")
        self.assertEqual(c.categories, ["animals"])

    def test_skills_and_radius_and_experience(self):
        c = self.parse("I'm a software developer and want to help a non-profit with website development.")
        self.assertIn("technology", c.categories)
        self.assertTrue(any("web" in s or "software" in s for s in c.skills))
        c = self.parse("Find opportunities within 10 kilometres of me that do not require previous experience.")
        self.assertEqual(c.radius_km, 10)
        self.assertTrue(c.location.use_my_location)
        self.assertEqual(c.experience_level, "none")

    def test_refinement_keeps_context(self):
        first = self.parse("Animal volunteering near Lower Hutt")
        refined = parser.merge(first, parser.parse("Only show roles on weekends", self.today, self.cats), "Only show roles on weekends")
        self.assertEqual(refined.location.city, "Lower Hutt")
        self.assertEqual(refined.weekdays, [5, 6])
        self.assertEqual(refined.categories, ["animals"])

    def test_api_returns_real_matches_respecting_capacity(self):
        opp, shift = make_opportunity(title="Dog Walking Buddy", category="animals", city="Lower Hutt", lat=-41.209, lng=174.908)
        full, fshift = make_opportunity(title="Full Cat Cuddling", category="animals", required=1, city="Lower Hutt", lat=-41.21, lng=174.91)
        from opportunities import services
        services.register(make_volunteer("z@example.com"), fshift, acknowledged=True)
        r = self.client.post("/api/ai/search", json.dumps({"message": "animal volunteering near Lower Hutt", "new": True}), content_type="application/json")
        data = r.json()
        titles = [x["title"] for x in data["results"]]
        self.assertIn("Dog Walking Buddy", titles)
        self.assertNotIn("Full Cat Cuddling", titles)
        self.assertTrue(all(x["available_positions"] > 0 for x in data["results"]))
        self.assertEqual(data["engine"], "offline")
        # Follow-up refinement uses the stored context
        r = self.client.post("/api/ai/search", json.dumps({"message": "Show only opportunities within 5 km"}), content_type="application/json")
        self.assertEqual(r.json()["criteria"]["location"]["city"], "Lower Hutt")
        self.assertEqual(r.json()["criteria"]["radius_km"], 5)

    def test_no_match_never_invents_results(self):
        r = self.client.post("/api/ai/search", json.dumps({"message": "arts volunteering in Invercargill tomorrow", "new": True}), content_type="application/json")
        data = r.json()
        self.assertEqual(data["results"], [])
        self.assertIn("couldn't find a match", data["reply"])

    def test_gemini_failure_falls_back(self):
        from unittest import mock
        make_opportunity(title="Dog Walking Buddy", category="animals")
        with self.settings(GEMINI_API_KEY="test"), mock.patch("ai.gemini.interpret", side_effect=RuntimeError("quota")):
            r = self.client.post("/api/ai/search", json.dumps({"message": "dogs", "new": True}), content_type="application/json")
        self.assertEqual(r.json()["engine"], "offline")
        self.assertEqual(r.status_code, 200)
