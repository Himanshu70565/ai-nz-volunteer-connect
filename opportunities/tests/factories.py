from datetime import timedelta

from django.utils import timezone

from accounts.models import User, VolunteerProfile
from opportunities.models import Category, Opportunity, Shift
from organisations.models import Organisation

_n = [0]


def make_volunteer(email="vol@example.com", **profile):
    user = User.objects.create_user(email, "pw-Strong-123", role=User.VOLUNTEER, email_verified_at=timezone.now())
    VolunteerProfile.objects.create(user=user, full_name=profile.pop("full_name", email.split("@")[0].title()), **profile)
    return user


def make_org(verified=True):
    _n[0] += 1
    owner = User.objects.create_user(f"org{_n[0]}@example.org", "pw-Strong-123", role=User.ORGANISATION, email_verified_at=timezone.now())
    return Organisation.objects.create(
        owner=owner, name=f"Test Trust {_n[0]}", description="We help.", city="Wellington", contact_person="Aroha",
        contact_email=f"team{_n[0]}@example.org",
        verification_status=Organisation.VERIFIED if verified else Organisation.PENDING,
    )


def make_opportunity(required=10, start=None, hours=3, org=None, status=Opportunity.PUBLISHED, category="environment",
                     city="Wellington", lat=-41.2865, lng=174.7762, **kw):
    org = org or make_org()
    start = start or (timezone.now() + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
    opp = Opportunity.objects.create(
        organisation=org, title=kw.pop("title", "Beach Clean-up Volunteer"), summary="Help clean up the beach.",
        description="Join us to clean up the beach.", category=Category.objects.get(slug=category),
        responsibilities="Pick up litter\nSort recycling", address="Lyall Bay", city=city, latitude=lat, longitude=lng,
        contact_name="Aroha", contact_email=org.contact_email, status=status, published_at=timezone.now(),
        start_datetime=start, end_datetime=start + timedelta(hours=hours), **kw,
    )
    shift = Shift.objects.create(opportunity=opp, start_datetime=start, end_datetime=start + timedelta(hours=hours), required_volunteers=required)
    return opp, shift
