"""Calendar invitations: Google Calendar template links and RFC 5545 .ics files.

We never claim an event was added to someone's calendar: these are links and
attachments the volunteer chooses to use.
"""
from datetime import timezone as dt_tz
from urllib.parse import urlencode

from django.conf import settings
from django.utils import timezone


def _utc(dt):
    return dt.astimezone(dt_tz.utc).strftime("%Y%m%dT%H%M%SZ")


def _details(shift):
    o = shift.opportunity
    lines = [o.summary, "", f"Organised by {o.organisation.name}.", f"Contact: {o.contact_name} <{o.contact_email}>"
             + (f", {o.contact_phone}" if o.contact_phone else "")]
    if o.what_to_bring:
        lines.append(f"Bring: {o.what_to_bring}")
    lines.append(f"Details: {settings.SITE_URL}{o.get_absolute_url()}")
    return "\n".join(lines)


def location_text(o):
    return ", ".join(p for p in [o.address, o.suburb, o.city] if p)


def google_calendar_url(shift):
    o = shift.opportunity
    return "https://calendar.google.com/calendar/render?" + urlencode({
        "action": "TEMPLATE",
        "text": f"Volunteering: {o.title}",
        "dates": f"{_utc(shift.start_datetime)}/{_utc(shift.end_datetime)}",
        "details": _details(shift),
        "location": location_text(o),
        "ctz": "Pacific/Auckland",
    })


def _esc(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line):
    out, b = [], line.encode()
    while len(b) > 74:
        cut = 74
        while (b[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode())
        b = b" " + b[cut:]
    out.append(b.decode())
    return "\r\n".join(out)


def ics_for(registration, cancelled=False):
    shift, o = registration.shift, registration.opportunity
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{settings.BRAND['name']}//Volunteering//EN", "CALSCALE:GREGORIAN",
        f"METHOD:{'CANCEL' if cancelled else 'PUBLISH'}", "BEGIN:VEVENT",
        f"UID:registration-{registration.pk}@{settings.SITE_URL.split('://')[-1]}",
        f"DTSTAMP:{_utc(timezone.now())}", f"DTSTART:{_utc(shift.start_datetime)}", f"DTEND:{_utc(shift.end_datetime)}",
        f"SUMMARY:{_esc('Volunteering: ' + o.title)}", f"LOCATION:{_esc(location_text(o))}",
        f"DESCRIPTION:{_esc(_details(shift))}", f"URL:{settings.SITE_URL}{o.get_absolute_url()}",
        f"STATUS:{'CANCELLED' if cancelled else 'CONFIRMED'}", f"SEQUENCE:{1 if cancelled else 0}",
    ]
    if o.latitude is not None and o.longitude is not None:
        lines.append(f"GEO:{o.latitude:.6f};{o.longitude:.6f}")
    if not cancelled:
        lines += ["BEGIN:VALARM", "TRIGGER:-PT2H", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(o.title)}", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
