# Aotearoa Volunteer Connect

**Give a little time. Make a real difference.** A volunteer opportunity marketplace for
Aotearoa New Zealand: organisations post opportunities and say how many people they need;
volunteers find them by browsing, filtering by location, or simply describing their
availability to an AI-powered search; places are confirmed atomically, with emails and
calendar invites.

(The name is temporary and configurable through `BRAND_NAME`.)

## Highlights

- **Browse without an account.** Sign-up is only needed to volunteer. After sign-in you return to the same opportunity.
- **AI search.** "I'm free tomorrow 10–2 near Wellington, keen on environmental stuff" becomes structured filters (Gemini, with an offline fallback), then a real database query, with a reason for each match.
- **Capacity you can trust.** Atomic conditional updates, database constraints and a partial unique index. Tested: six simultaneous requests for the last place produce exactly one booking.
- **Emails + calendar.** Confirmation (with .ics and an "Add to Google Calendar" link), organisation alerts, cancellations, a "team complete" email and reminders. Idempotent and retryable; never reported as sent unless the provider confirms it.
- **Organisations.** Verified by an admin before publishing; multi-shift editor; volunteer list with consent-aware details; CSV export; approve, attendance, cancel or complete events.
- **Privacy (NZ Privacy Act 2020).** Purpose-limited sharing, per-event consent for phone and emergency contact, data export, account deletion, audit log.
- **Accessible, warm UI.** Keyboard and screen-reader friendly, mobile-first, no external CSS/JS dependencies.

## Stack

Python 3.12 · Django 5 · PostgreSQL · Google Gemini (`google-genai`) · Resend · server-rendered templates

## Run locally

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env            # add keys if you have them; everything works without
createdb volunteer_connect
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver
```

Open http://localhost:8000. The seed command creates fictional sample organisations and
opportunities, plus local admin, volunteer and organisation accounts; their logins are listed
at the top of `opportunities/management/commands/seed_demo.py`.

### Integrations (all optional in development)

| Variable | Enables | Without it |
|---|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini interpretation of search requests | Built-in rule-based interpreter |
| `RESEND_API_KEY`, `EMAIL_FROM` | Real email delivery | Emails stored in the admin email log, marked "not sent" |
| `GOOGLE_MAPS_API_KEY` | Geocoding any NZ address | Built-in list of NZ towns and suburbs |

### Scheduled jobs (cron, every 15–60 minutes)

```bash
.venv/bin/python manage.py send_reminders            # 24h and 2h reminders (REMINDER_HOURS)
```

```bash
.venv/bin/python manage.py retry_emails              # retry failed emails; never double-sends
```

```bash
.venv/bin/python manage.py close_past_opportunities  # finished events leave the listings
```

## Tests

```bash
.venv/bin/python manage.py test
```

33 tests cover the brief's business scenarios A–J, the acceptance-criteria workflows, the
concurrency race, permissions, and the AI interpreter.

## Docs

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) covers the architecture, capacity guarantees,
AI flow, data model, API, integrations and roadmap.
