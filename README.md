# Aotearoa Volunteer Connect

**Give a little time. Make a real difference.**

A website that connects volunteers with local organisations across Aotearoa New Zealand.
Organisations post what they need, and volunteers find something that fits and sign up in a few taps.

## What it does

**For volunteers**
- Browse opportunities without an account, and filter by what, where and when.
- Ask the AI in plain words, like *"I'm free Saturday morning near Petone and love animals"*, by typing or tapping 🎤 to speak.
- Sign up, get a confirmation email and calendar invite, and cancel easily if plans change.

**For organisations**
- Say or type a rough note, like *"need 6 people sat 9–12 to plant trees at Lyall Bay"*, and the AI drafts the listing for you to check.
- See who's coming, export the list, and mark attendance.

**Behind the scenes**
- Places can't be overbooked, even when many people sign up at once.
- An admin verifies every organisation before its listings go live.
- Privacy follows the NZ Privacy Act 2020: phone numbers are shared only with consent, and people can download their data or delete their account.

## Run it locally

You need **Python 3.12** and **PostgreSQL**.

```bash
python -m venv .venv
.venv\Scripts\activate               # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env               # Windows   (Mac/Linux: cp .env.example .env)
```

Open `.env` and fill in `DB_USER`, `DB_PASSWORD` and `DEMO_PASSWORD` (a password of your choice, at least 10 characters, for the demo accounts). Then create the database and start the app:

```bash
createdb -U postgres volunteer_connect
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Go to **http://localhost:8000**.

### Demo logins

The `seed_demo` command creates fictional sample data. Every demo account uses the password you set as `DEMO_PASSWORD`.

| Email | Account |
|---|---|
| `volunteer@volunteer.test` | Volunteer |
| `org@volunteer.test` | Organisation |
| `admin@volunteer.test` | Admin |

## Optional keys

Everything works without these keys. Add them to `.env` to switch on the real services.

| Key | Turns on | Without it |
|---|---|---|
| `GEMINI_API_KEY` | Smarter AI search, the AI listing writer and voice transcription | Built-in rule-based AI; voice uses the browser's own dictation (Chrome or Edge) |
| `RESEND_API_KEY` | Real emails | Emails are logged in the admin panel instead of being sent |
| `GOOGLE_MAPS_API_KEY` | Finding any NZ address | A built-in list of NZ towns and suburbs |

## Tests

```bash
python manage.py test --noinput
```

## Stack

Django 5 · PostgreSQL · Google Gemini · Resend · plain HTML, CSS and JavaScript

More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
