# Aotearoa Volunteer Connect: architecture & plan

![How it works: animated architecture](architecture.gif)

The brief recommended Next.js/TypeScript; the project uses **Python 3.12 + Django 5 +
PostgreSQL** by the team's choice, with the official Python SDKs for each integration
(`google-genai` for Gemini, `resend` for email). Everything else follows the brief.

## 1. Architecture

```
Browser: server-rendered Django templates, one CSS file, ~150 lines of progressive JS
   │  HTML forms  +  JSON API (/api/…)
   ▼
Views (thin)  ─────────────►  opportunities.services   capacity, registration, cancellation, lifecycle
                              opportunities.search     ONE search engine: filters, distance (SQL haversine), sorting
                              ai.service               interpret → validate → search → explain
                                ├─ ai.gemini           Gemini structured output (server-side key)
                                └─ ai.parser           offline interpreter + conversation merge
                              notify.messages/email    idempotent emails, in-app notifications
                              notify.calendar          Google Calendar links, RFC 5545 .ics
                              core.geo / nz_places     geocoding adapter, NZ gazetteer, distance
   ▼
PostgreSQL (constraints + partial unique index + atomic conditional UPDATEs)
```

Apps: `accounts` (custom User with roles, volunteer profile, verification, privacy),
`organisations` (profile, opportunity editor, volunteer management), `opportunities`
(marketplace, sign-up flow, services, search), `notify` (email + calendar + notifications),
`ai` (natural-language search), `core` (geo, audit log, reports, admin area, JSON API).

## 2. The capacity guarantee

`Shift` is the unit of capacity (a one-time event has one shift).
`available = required_volunteers − confirmed_count`, read from the database every time.

- **Sign up**: one statement claims a place:
  `UPDATE shift SET confirmed_count = confirmed_count + 1, status = … WHERE id = ? AND status = 'open' AND confirmed_count < required_volunteers`.
  Postgres row-locks the shift; a concurrent request re-evaluates the WHERE after the first
  commits and matches 0 rows, so only one person gets the last place (tested with 6 threads).
  The registration row is inserted in the same transaction.
- **Duplicates**: partial unique index `(volunteer, shift) WHERE status IN ('pending','confirmed')`.
  A racing double-submit hits the index and the whole transaction (including the increment) rolls back.
- **Never overbooked**: `CHECK (confirmed_count <= required_volunteers)` as a last line of defence.
- **Cancellation**: `UPDATE registration SET status='cancelled' WHERE id=? AND status IN (active)`.
  Only if that changed a row do we release a place, so repeated requests can't release twice.
  Places on a cancelled opportunity are never released.
- **Approval-based roles**: pending sign-ups take no place; the place is claimed atomically on approval.
- **Emails after commit**: sent via `transaction.on_commit`, wrapped so a failure is logged and
  never undoes or blocks a sign-up.

## 3. AI search flow

1. User message (+ previous filters and last few turns, kept in the session).
2. Gemini (`GEMINI_MODEL`, default `gemini-3-flash-preview`) returns `SearchCriteria` JSON via
   structured output. The prompt includes today's date/time in Pacific/Auckland and the
   allowed category slugs. Without a key, or on any error, the offline parser is used.
3. `ai.schema.validate` drops anything malformed or out of range.
4. `opportunities.search` queries PostgreSQL: public, verified, upcoming, with free places,
   matching shift date/time/weekday, distance and category.
5. Each result gets plain-language reasons built from real data.
6. No matches → suggestions that were each re-checked against the database (wider radius,
   other dates, other categories, towns that do have matches). Nothing is invented.

## 4. Data model (main tables)

| Table | Notes |
|---|---|
| `accounts_user` | email (unique), role volunteer/organisation/admin, `email_verified_at`, notification prefs |
| `accounts_volunteerprofile` | name, phone, city/suburb, lat/lng, skills/interests/languages (JSON), emergency contact, phone-sharing default |
| `organisations_organisation` | profile, `verification_status` + who/when/note of verification |
| `opportunities_category` | admin-managed; `keywords` help search & AI |
| `opportunities_opportunity` | details, location, requirements & safeguarding flags, status, derived start/end |
| `opportunities_shift` | start/end, `required_volunteers`, `confirmed_count`, status; CHECK constraints |
| `opportunities_registration` | volunteer, shift, status, consent flags, confirmed/cancelled timestamps, who cancelled; partial unique index |
| `notify_emaillog` | `dedupe_key` (unique), full content for safe retry, status sent/failed/dev_logged, attempts |
| `notify_notification` | in-app notifications |
| `core_auditlog` | actor, action, entity, metadata |
| `core_report` | reported listings and their resolution |

## 5. API

Public: `GET /api/opportunities` (same filters as the listing page, `limit`/`offset`),
`GET /api/opportunities/:id`, `GET /api/categories`, `POST /api/ai/search {message, new}`.
Volunteer: `GET|PUT /api/profile`, `GET /api/volunteer/dashboard`, `GET /api/volunteer/registrations`,
`POST /api/opportunities/:id/register {shift_id, acknowledged, note, share_phone}` (409 on full/duplicate),
`POST /api/registrations/:id/cancel`.
Organisation: `POST /api/organisations`, `GET|PUT /api/organisations/me`,
`GET|POST /api/organisations/opportunities` (POST takes `shifts: [{start, end, required_volunteers}]`, `publish`),
`PUT /api/organisations/opportunities/:id`, `GET /api/organisations/opportunities/:id/volunteers`.
Notifications: `GET /api/notifications`, `POST /api/notifications/read {ids?}`.
Session auth + CSRF; every endpoint is scoped to the caller's own data.

## 6. External services & fallbacks

| Need | Production | Without credentials |
|---|---|---|
| AI interpretation | Gemini via `google-genai`, `GEMINI_API_KEY` | Offline rule-based parser (same schema, same database search) |
| Email | Resend, `RESEND_API_KEY` | Stored in the email log as "Not sent (development mode)"; UI never claims delivery |
| Geocoding | Google Geocoding, `GOOGLE_MAPS_API_KEY` | Built-in NZ place list (~45 cities/suburbs) |
| Calendar | Google Calendar template link + .ics attachment | Same (no OAuth needed; we never claim an event was added) |
| Scheduling | cron / platform scheduler | Run the management commands manually |

## 7. Business-rule scenarios (all covered by tests)

A normal registration · B last place race · C cancellation reopens a place · D duplicate rejected ·
E cancelled event never reopens places · F expired events leave listings · G email failure keeps
the registration and retries once · H AI no-match never invents · I location denied → manual
search · J late cancellation warns and shows organiser contact but still allows cancelling.

## 8. Phases

1. ✅ Foundation: Django/Postgres, roles, auth + email verification + reset, profiles, landing
2. ✅ Marketplace: org dashboard, opportunity editor with shifts, publish rules, listings, detail, filters, location
3. ✅ Registration: 5-step confirmation, atomic capacity, duplicates, cancellation, volunteer list + CSV
4. ✅ Notifications: confirmation/organisation/cancellation/full/reminder emails, .ics, Google Calendar links
5. ✅ AI search: Gemini structured output, validation, real DB search, refinements, no-match help
6. ✅ Polish: admin area (verify orgs, suspend, categories, reports, audit, email log), privacy tools, tests
7. ⏭ Next: map view (Google Maps JS), Google OAuth sign-in, direct Google Calendar API (with consent),
   background worker for emails, rate limiting, image resizing, PostGIS if listings grow large,
   te reo Māori interface translation.
