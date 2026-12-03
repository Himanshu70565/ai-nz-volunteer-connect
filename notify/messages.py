"""What we tell people, by email and in-app, when something happens.

Each sender builds the message once and hands it to `queue_email` with a
dedupe key tied to the event, so retries and repeated requests never send
duplicates. Transactional emails (confirmations, cancellations) are always
sent; reminders and update emails respect the user's preferences.
"""
from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from core.timefmt import hour12

from .calendar import google_calendar_url, ics_for, location_text
from .email import queue_email
from .models import Notification


def notify_in_app(user, type_, title, message, link=""):
    return Notification.objects.create(user=user, type=type_, title=title[:160], message=message[:1000], link=link)


def _when(shift):
    s, e = timezone.localtime(shift.start_datetime), timezone.localtime(shift.end_datetime)
    return f"{s:%A} {s.day} {s:%B %Y}, {hour12(s)}:{s:%M %p} – {hour12(e)}:{e:%M %p}".replace(":00 ", " ")


def _send(*, key, to, kind, subject, heading, intro, details=(), paragraphs=(), buttons=(), ref="", attachment=None):
    ctx = {"brand": settings.BRAND, "heading": heading, "intro": intro, "details": details, "paragraphs": paragraphs,
           "buttons": buttons, "site_url": settings.SITE_URL}
    text = render_to_string("email/message.txt", ctx)
    html = render_to_string("email/message.html", ctx)
    return queue_email(dedupe_key=key, to=to, template_type=kind, subject=subject, text=text, html=html,
                       reference_id=ref, attachment=attachment)


def _event_details(reg):
    o, sh = reg.opportunity, reg.shift
    d = [("What", o.title), ("Organisation", o.organisation.name), ("When", _when(sh)), ("Where", location_text(o))]
    d.append(("Contact", f"{o.contact_name} · {o.contact_email}" + (f" · {o.contact_phone}" if o.contact_phone else "")))
    return d


def _url(path):
    return f"{settings.SITE_URL}{path}"


# --- Volunteer-facing ---------------------------------------------------------

def volunteer_confirmed(reg):
    o, user = reg.opportunity, reg.volunteer
    paragraphs = []
    if o.responsibility_list:
        paragraphs.append("What you'll be doing: " + "; ".join(o.responsibility_list))
    if o.what_to_bring:
        paragraphs.append(f"Please bring: {o.what_to_bring}")
    if o.special_instructions:
        paragraphs.append(o.special_instructions)
    paragraphs.append(f"Plans change. If you can't make it, please cancel from your dashboard so someone else can take your place"
                      f" (ideally at least {o.cancellation_notice_hours} hours before).")
    log = _send(
        key=f"confirmed:{reg.pk}", to=user.email, kind="volunteer_confirmed", ref=reg.pk,
        subject="Your volunteering place is confirmed!",
        heading=f"You're in, {user.display_name}!", intro="Thank you for stepping up. Your contribution is making a difference.",
        details=_event_details(reg), paragraphs=paragraphs,
        buttons=[("Add to Google Calendar", google_calendar_url(reg.shift)), ("View my volunteering", _url("/me/"))],
        attachment=("volunteering.ics", ics_for(reg)),
    )
    notify_in_app(user, "confirmed", f"You're in: {o.title}", f"{_when(reg.shift)} · {o.city}", o.get_absolute_url())
    return log


def volunteer_pending(reg):
    o, user = reg.opportunity, reg.volunteer
    notify_in_app(user, "pending", f"Thanks for offering to help: {o.title}",
                  f"{o.organisation.name} will confirm your place soon.", "/me/")
    return _send(key=f"pending:{reg.pk}", to=user.email, kind="volunteer_pending", ref=reg.pk,
                 subject=f"Thanks for offering to help with {o.title}",
                 heading="Thank you for stepping up!",
                 intro=f"{o.organisation.name} reviews each sign-up for this role. We'll email you as soon as your place is confirmed.",
                 details=_event_details(reg))


def volunteer_cancelled(reg):
    o, user = reg.opportunity, reg.volunteer
    notify_in_app(user, "cancelled", f"Cancelled: {o.title}", "Your place has been released for someone else.", "/me/")
    return _send(key=f"cancelled:{reg.pk}", to=user.email, kind="volunteer_cancelled", ref=reg.pk,
                 subject=f"You've withdrawn from {o.title}",
                 heading="All sorted. Thanks for letting us know",
                 intro="Your place has been released so another volunteer can take it. We hope to see you at another opportunity soon.",
                 details=_event_details(reg), buttons=[("Find another opportunity", _url("/opportunities/"))],
                 attachment=("cancelled.ics", ics_for(reg, cancelled=True)))


def opportunity_cancelled_for_volunteer(reg):
    o, user = reg.opportunity, reg.volunteer
    notify_in_app(user, "opportunity_cancelled", f"{o.title} has been cancelled", o.cancellation_reason or "The organisation cancelled this event.", "/me/")
    return _send(key=f"opp-cancelled:{reg.pk}", to=user.email, kind="opportunity_cancelled", ref=reg.pk,
                 subject=f"Update: {o.title} has been cancelled",
                 heading="This event has been cancelled",
                 intro=f"{o.organisation.name} has cancelled this opportunity. You don't need to do anything. Thank you for offering your time.",
                 details=_event_details(reg) + ([("Reason", o.cancellation_reason)] if o.cancellation_reason else []),
                 buttons=[("Find another opportunity", _url("/opportunities/"))],
                 attachment=("cancelled.ics", ics_for(reg, cancelled=True)))


def registration_rejected(reg):
    o, user = reg.opportunity, reg.volunteer
    notify_in_app(user, "rejected", f"Update on {o.title}", "The organisation wasn't able to offer you a place this time.", "/me/")
    return _send(key=f"rejected:{reg.pk}", to=user.email, kind="registration_rejected", ref=reg.pk,
                 subject=f"Update on {o.title}", heading="Thank you for offering to help",
                 intro=f"{o.organisation.name} wasn't able to offer you a place this time. There are plenty more ways to help nearby.",
                 buttons=[("Browse opportunities", _url("/opportunities/"))])


def reminder(reg, hours):
    o, user = reg.opportunity, reg.volunteer
    if not user.notify_reminders:
        return None
    return _send(key=f"reminder-{hours}:{reg.pk}", to=user.email, kind=f"reminder_{hours}h", ref=reg.pk,
                 subject=f"Reminder: {o.title} {'tomorrow' if hours >= 12 else 'soon'}",
                 heading=f"See you {'tomorrow' if hours >= 12 else 'soon'}!", intro="A quick reminder about your volunteering.",
                 details=_event_details(reg),
                 paragraphs=[f"Can't make it? Please cancel from your dashboard so someone else can help: {_url('/me/')}"],
                 buttons=[("Directions", f"https://www.google.com/maps/search/?api=1&query={location_text(o).replace(' ', '+')}")])


# --- Organisation-facing ------------------------------------------------------

def _volunteer_details(reg):
    v = reg.volunteer
    prof = getattr(v, "volunteer_profile", None)
    d = [("Volunteer", v.display_name), ("Email", v.email)]
    if reg.share_phone and prof and prof.phone:
        d.append(("Phone", prof.phone))
    if prof and prof.skills:
        d.append(("Skills", ", ".join(prof.skills)))
    if reg.note_to_organisation:
        d.append(("Their note", reg.note_to_organisation))
    return d


def _counts(shift):
    shift.refresh_from_db()
    return f"{shift.confirmed_count} of {shift.required_volunteers} confirmed · {shift.available} place{'s' if shift.available != 1 else ''} left"


def org_new_volunteer(reg):
    o = reg.opportunity
    org = o.organisation
    pending = reg.status == reg.PENDING
    title = f"{'New sign-up to review' if pending else 'One more person has joined the team!'}: {o.title}"
    notify_in_app(org.owner, "org_new_volunteer", title, f"{reg.volunteer.display_name} · {_when(reg.shift)}", f"/org/opportunities/{o.pk}/")
    if not org.owner.notify_new_volunteers:
        return None
    return _send(key=f"org-new:{reg.pk}", to=org.contact_email, kind="org_new_volunteer", ref=reg.pk, subject=title,
                 heading="One more person has joined the team!" if not pending else "Someone has offered to help",
                 intro=("Please review and confirm their place." if pending else "Here are their details for this shift."),
                 details=[("Opportunity", o.title), ("Shift", _when(reg.shift))] + _volunteer_details(reg) + [("Team", _counts(reg.shift))],
                 buttons=[("Manage volunteers", _url(f"/org/opportunities/{o.pk}/"))])


def org_volunteer_cancelled(reg):
    o = reg.opportunity
    org = o.organisation
    title = f"A place has reopened: {o.title}"
    notify_in_app(org.owner, "org_volunteer_cancelled", title, f"{reg.volunteer.display_name} withdrew from {_when(reg.shift)}", f"/org/opportunities/{o.pk}/")
    if not org.owner.notify_new_volunteers:
        return None
    return _send(key=f"org-cancel:{reg.pk}", to=org.contact_email, kind="org_volunteer_cancelled", ref=reg.pk, subject=title,
                 heading="A volunteer has withdrawn", intro="Their place is open again and visible to other volunteers.",
                 details=[("Opportunity", o.title), ("Shift", _when(reg.shift)), ("Volunteer", reg.volunteer.display_name),
                          ("Reason", reg.cancellation_reason or "Not given"), ("Team", _counts(reg.shift))],
                 buttons=[("Manage volunteers", _url(f"/org/opportunities/{o.pk}/"))])


def org_shift_full(shift):
    o = shift.opportunity
    org = o.organisation
    notify_in_app(org.owner, "org_full", f"Fully booked: {o.title}", f"Every place for {_when(shift)} is filled.", f"/org/opportunities/{o.pk}/")
    return _send(key=f"org-full:{shift.pk}:{shift.required_volunteers}", to=org.contact_email, kind="org_full", ref=shift.pk,
                 subject=f"Your team is complete: {o.title}", heading="Your team is complete 🎉",
                 intro=f"All {shift.required_volunteers} places for {_when(shift)} are filled.",
                 buttons=[("See your volunteers", _url(f"/org/opportunities/{o.pk}/"))])


def org_verification_update(org):
    verified = org.is_verified
    notify_in_app(org.owner, "org_verification", "Your organisation is verified" if verified else "Organisation verification update",
                  "You can now publish opportunities." if verified else (org.verification_note or "Please check your organisation details."), "/org/")
    return _send(key=f"org-verify:{org.pk}:{org.verification_status}:{timezone.now():%Y%m%d%H%M}", to=org.contact_email, kind="org_verification",
                 ref=org.pk, subject="You're verified. Start finding volunteers!" if verified else "Update on your organisation",
                 heading="Kia ora, you're verified!" if verified else "An update on your organisation",
                 intro="You can now publish opportunities for volunteers across Aotearoa." if verified else (org.verification_note or "Please review your details."),
                 buttons=[("Go to your dashboard", _url("/org/"))])


def verify_email(user, link):
    return _send(key=f"verify:{user.pk}:{timezone.now():%Y%m%d%H%M%S}", to=user.email, kind="verify_email", ref=user.pk,
                 subject=f"Confirm your email for {settings.BRAND['name']}", heading="Kia ora! Please confirm your email",
                 intro="One click and you're ready to volunteer. This link expires in 3 days.", buttons=[("Confirm my email", link)])
