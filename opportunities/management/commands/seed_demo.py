"""Realistic development data: organisations and opportunities across Aotearoa.

    python manage.py seed_demo          # adds demo data (idempotent: skips if present)
    python manage.py seed_demo --reset  # wipes the demo accounts and recreates them

Demo accounts (all use the password in the DEMO_PASSWORD environment variable):
    admin@volunteer.test      platform administrator
    volunteer@volunteer.test  volunteer (Wellington)
    org@volunteer.test        organisation: Wellington Coast Care Trust
All organisations below are fictional sample data, verified by the seeding
admin with a note saying so. They are not real groups.
"""
import os
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User, VolunteerProfile
from core import nz_places
from opportunities.models import Category, Opportunity, Shift
from opportunities.services import refresh_dates
from organisations.models import Organisation


ORGS = [
    ("org@volunteer.test", "Wellington Coast Care Trust", "charity", "Wellington", "Lyall Bay", "We look after Wellington's south coast: dunes, beaches and the little blue penguins who live there.", "Hana Ngata"),
    ("kai@volunteer.test", "Kai for All Pōneke", "charity", "Wellington", "Newtown", "A community food rescue and food bank feeding whānau across Wellington every week.", "Sam Patel"),
    ("paws@volunteer.test", "Hutt Valley Animal Haven", "charity", "Lower Hutt", "Naenae", "A no-kill shelter rehoming cats, dogs and rabbits in the Hutt Valley.", "Grace Liu"),
    ("akl@volunteer.test", "Tāmaki Makaurau Reading Mates", "community", "Auckland", "Manukau", "Volunteer reading buddies helping tamariki build confidence after school.", "Mele Tupou"),
    ("chch@volunteer.test", "Ōtautahi Green Corridors", "community", "Christchurch", "Riccarton", "Native planting and pest trapping in Christchurch's red zone and river corridors.", "Tom Fraser"),
    ("tech@volunteer.test", "Digital Seniors Aotearoa", "social_enterprise", "Hamilton", "", "Patient, friendly tech help so older New Zealanders can stay connected.", "Priya Nair"),
    ("dun@volunteer.test", "Dunedin Fringe Volunteers", "community", "Dunedin", "", "The volunteer crew behind Dunedin's community arts festival.", "Ella McKenzie"),
    ("tga@volunteer.test", "Bay of Plenty Surf Life Support", "sports", "Tauranga", "Mount Maunganui", "Community events and junior surf days at the Mount.", "Rawiri Walker"),
]

# org index, title, category, summary, responsibilities, days ahead (list), start hour, hours, volunteers, extra
OPPS = [
    (0, "Beach Clean-up Volunteer", "environment", "Help clean up Lyall Bay beach and record what we find for a national litter survey.",
     "Collect litter along the beach and dunes\nSort recycling from rubbish\nRecord finds on our survey sheets", [2, 9, 16], 10, 3, 10,
     dict(is_outdoor=True, address="Lyall Bay Parade, near the surf club", suburb="Lyall Bay", what_to_bring="Sunhat, water bottle, closed shoes", training_provided=True)),
    (0, "Little Blue Penguin Nest Box Monitors", "animals", "Join a small team checking penguin nest boxes along the south coast at dusk.",
     "Check nest boxes quietly with a ranger\nRecord eggs and chicks\nReport any damaged boxes", [5, 19], 19, 2, 4,
     dict(is_outdoor=True, address="Owhiro Bay Road", suburb="Owhiro Bay", min_age=16, experience_level="some", physical_requirements="Walking on uneven rocky ground")),
    (1, "Food Bank Packing Shift", "food", "Pack weekly food parcels for families across Wellington.",
     "Sort donated food\nPack parcels to a checklist\nLoad parcels for delivery drivers", [1, 3, 8, 10], 10, 3, 8,
     dict(address="12 Riddiford Street", suburb="Newtown", accessibility_info="Ground floor, step-free access")),
    (1, "Community Kitchen Cook", "food", "Cook a big, healthy community dinner with our kitchen lead.",
     "Prep vegetables\nCook alongside our chef\nServe and clean down", [4, 11], 15, 4, 5,
     dict(address="12 Riddiford Street", suburb="Newtown", what_to_bring="Hair tie, closed shoes", training_provided=True)),
    (2, "Dog Walking Buddy", "animals", "Take our shelter dogs for a walk and a bit of fun outside the kennels.",
     "Walk dogs on our set routes\nRecord each walk\nGive lots of pats", [2, 3, 9, 10], 9, 2, 6,
     dict(address="45 Naenae Road", suburb="Naenae", is_outdoor=True, min_age=16, training_provided=True)),
    (2, "Cattery Socialiser", "animals", "Spend calm time with shy cats so they're ready for adoption.",
     "Sit quietly with cats\nPlay gentle games\nNote their progress", [6, 13], 13, 2, 3,
     dict(address="45 Naenae Road", suburb="Naenae")),
    (3, "After-school Reading Buddy", "education", "Read with a young learner once a week and help them love books.",
     "Read together for 45 minutes\nPlay word games\nCelebrate small wins", [1, 8, 15], 15, 1, 6,
     dict(address="Manukau Library, 3 Osterley Way", suburb="Manukau", police_vetting_required=True, works_with_children_or_vulnerable=True,
          requires_approval=True, references_required=True, training_provided=True)),
    (4, "Native Planting Day", "environment", "Plant 2,000 native seedlings along the Ōtākaro Avon River.",
     "Dig and plant seedlings\nPlace plant guards\nShare morning tea!", [3, 17], 9, 4, 30,
     dict(address="Avon River corridor, Avonside Drive", suburb="Avonside", is_outdoor=True, what_to_bring="Gloves, gumboots, raincoat")),
    (4, "Predator Trap Check", "environment", "Check and reset predator traps protecting native birds.",
     "Walk a trap line\nReset and re-bait traps\nRecord catches in the app", [4, 11, 18], 8, 3, 3,
     dict(address="Travis Wetland car park", suburb="Burwood", is_outdoor=True, experience_level="some", own_transport_required=True)),
    (5, "Tech Help Café Volunteer", "technology", "Help older people with phones, email and online banking safety.",
     "Answer tech questions patiently\nShow how to spot scams\nMake a cuppa", [2, 9, 16], 10, 2, 5,
     dict(address="Hamilton Central Library, Garden Place", required_skills=["Smartphones", "Patience"])),
    (5, "Volunteer Website Developer", "technology", "Help rebuild our small charity website and make it accessible.",
     "Improve our WordPress site\nFix accessibility issues\nShow staff how to update pages", [7, 14], 18, 2, 2,
     dict(address="Remote / Hamilton office", required_skills=["Web development", "WordPress", "Accessibility"], experience_level="experienced")),
    (6, "Festival Welcome Crew", "events", "Welcome festival-goers, hand out programmes and help people find their way.",
     "Staff the info tent\nHand out programmes\nHelp with crowd flow", [12, 13], 11, 5, 15,
     dict(address="The Octagon", suburb="Central Dunedin", is_outdoor=True)),
    (7, "Junior Surf Day Helper", "sports", "Help run a fun beach day for kids learning surf safety.",
     "Set up the beach course\nHelp kids with activities\nKeep the beach tidy", [6], 9, 4, 12,
     dict(address="Main Beach, Marine Parade", suburb="Mount Maunganui", is_outdoor=True, works_with_children_or_vulnerable=True,
          police_vetting_required=True)),
    (1, "Street Appeal Collector", "fundraising", "Collect donations for our winter food appeal at a busy spot in the city.",
     "Hold a collection bucket\nSmile and say thank you\nCount the bucket at the end", [1], 11, 2, 1,
     dict(address="Cuba Street Mall", suburb="Te Aro")),
]


class Command(BaseCommand):
    help = "Seed realistic development data across Aotearoa New Zealand"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        password = os.environ.get("DEMO_PASSWORD", "")
        if len(password) < 10:
            raise CommandError("Set DEMO_PASSWORD (at least 10 characters) in .env or your host's environment first. "
                               "It becomes the password for every demo account.")
        demo_emails = ["admin@volunteer.test", "volunteer@volunteer.test", "newgroup@volunteer.test"] + [o[0] for o in ORGS]
        if opts["reset"]:
            User.objects.filter(email__in=demo_emails).delete()
        if User.objects.filter(email="admin@volunteer.test").exists():
            self.stdout.write("Demo data already present (use --reset to recreate).")
            return
        now = timezone.now()
        admin = User.objects.create_superuser("admin@volunteer.test", password, email_verified_at=now, first_name="Admin")
        vol = User.objects.create_user("volunteer@volunteer.test", password, role=User.VOLUNTEER, email_verified_at=now)
        wlg = nz_places.lookup("Te Aro")
        VolunteerProfile.objects.create(user=vol, full_name="Aroha Williams", city="Wellington", suburb="Te Aro",
                                        latitude=wlg["lat"], longitude=wlg["lng"], phone="021 555 0199", skills=["First aid", "Cooking"],
                                        interests=["environment", "animals", "food"], languages=["English", "te reo Māori"],
                                        availability="Weekends and some weekday evenings")
        orgs = []
        for email, name, kind, city, suburb, desc, contact in ORGS:
            owner = User.objects.create_user(email, password, role=User.ORGANISATION, email_verified_at=now, first_name=contact.split()[0])
            place = nz_places.lookup(suburb) or nz_places.lookup(city)
            orgs.append(Organisation.objects.create(
                owner=owner, name=name, organisation_type=kind, description=desc, city=city, region=place["region"],
                latitude=place["lat"], longitude=place["lng"], contact_person=contact, contact_email=email, website="",
                verification_status=Organisation.VERIFIED, verified_by=admin, verified_at=now,
                verification_note="Development sample data: fictional organisation, verified by the seed script.",
            ))
        cats = {c.slug: c for c in Category.objects.all()}
        today = timezone.localdate()
        for oi, title, cat, summary, resp, days, hour, hours, need, extra in OPPS:
            org = orgs[oi]
            extra = dict(extra)
            loc = nz_places.lookup(extra.get("suburb", "")) or nz_places.lookup(org.city)
            opp = Opportunity.objects.create(
                organisation=org, title=title, summary=summary, category=cats[cat], responsibilities=resp,
                description=summary + " Everyone is welcome. We'll show you everything you need on the day, and there's always a cuppa.",
                city=org.city, region=org.region, latitude=loc["lat"] + 0.002 * oi, longitude=loc["lng"],
                contact_name=org.contact_person, contact_email=org.contact_email, status=Opportunity.PUBLISHED, published_at=now,
                kind=Opportunity.SHIFTS if len(days) > 1 else Opportunity.ONE_TIME, **extra,
            )
            for d in days:
                start = datetime.combine(today + timedelta(days=d), time(hour), tzinfo=timezone.get_current_timezone())
                Shift.objects.create(opportunity=opp, start_datetime=start, end_datetime=start + timedelta(hours=hours), required_volunteers=need)
            refresh_dates(opp)
        # One organisation awaiting verification, to demo the admin workflow.
        pending_owner = User.objects.create_user("newgroup@volunteer.test", password, role=User.ORGANISATION, email_verified_at=now)
        Organisation.objects.create(owner=pending_owner, name="Porirua Community Garden", organisation_type="community",
                                    description="A shared garden growing kai for local families.", city="Porirua", region="Wellington",
                                    latitude=-41.1339, longitude=174.84, contact_person="Lisi Fale", contact_email="newgroup@volunteer.test")
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(ORGS)} organisations and {len(OPPS)} opportunities. Accounts are listed in {__file__}."))
