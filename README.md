<div align="center">

# 🌿 Aotearoa Volunteer Connect

### Give a little time. Make a real difference.

**Say when you're free and how you'd like to help. AI finds a real volunteering spot that still has room.**

[**🚀 Try the live app**](https://volunteer-connect-bmmg.onrender.com/) &nbsp;·&nbsp; [How it works](#-how-the-ai-works) &nbsp;·&nbsp; [Run it locally](#-run-it-locally)

![Django](https://img.shields.io/badge/Django-5-0b6e5b?logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-constraints%20%2B%20row%20locks-1d6f99?logo=postgresql&logoColor=white)
![Gemini](https://img.shields.io/badge/Google%20Gemini-structured%20output-ffc233?logo=googlegemini&logoColor=0b2233)
![Tests](https://img.shields.io/badge/tests-53%20passing-0b6e5b)
![Deployed](https://img.shields.io/badge/deployed-Render-0b2233?logo=render&logoColor=white)

<img src="docs/screenshots/home.png" alt="Home page: a night-sky hero with the Southern Cross, and one box to describe when you're free" width="900">

</div>

---

## 💡 The problem

People want to volunteer, but their free time comes in small gaps. Volunteering sites list hundreds of roles, often with no dates or times, and no way to tell whether a role still needs anyone. Finding one spot can take longer than the volunteering itself.

Small organisations have the opposite problem. They need six people on Saturday morning, and no time to chase them.

Everything else has moved to AI: we ask for what we want in our own words. **So why are we still clicking through filters to find a way to help?**

## ✨ Our answer

Type one sentence or record a voice note, such as *"I'm free Sunday morning near Petone and love animals"*. You get real opportunities that fit your time, your place and your causes, and that **still have places left**.

<p align="center"><img src="docs/screenshots/ai-search.png" alt="AI search turns a sentence into date, distance and cause filters, and shows a matching opportunity" width="850"></p>

---

## 🧭 Features

### 🙋 For volunteers
| | |
|---|---|
| **✨ Ask in your own words** | Gemini turns a sentence into real filters: dates, times, distance and causes. You can keep chatting to refine it, e.g. *"something closer"* or *"weekends only"*. |
| **🎤 Or just say it** | Tap **Speak**. Gemini transcribes your voice note and runs the search in one step. Browsers without that fall back to their built-in dictation. |
| **✅ Every result explains itself** | *"Fits your time: Sun 6 Dec, 9–11am · 3.9 km from Petone · Training provided"* |
| **🔎 Simple browsing too** | Choose what, where and when, with one tap for each cause. No account needed to look around. |
| **⚡ Sign up in under a minute** | Your place is confirmed instantly, with an email, a Google Calendar link and an `.ics` invite. |
| **↩️ Cancel in two taps** | The place goes straight back to someone else. |
| **📊 Your impact** | A dashboard of upcoming shifts, hours volunteered and organisations supported. |

### 🏢 For organisations
| | |
|---|---|
| **🪄 AI listing writer** | Jot a note the way you'd text a friend: *"need 6 people sat 9–12 to plant natives at Lyall Bay"*. Get back a complete draft with title, description, category and shifts. You can type the note or say it. |
| **🧑‍🤝‍🧑 Know who's coming** | Live counts for every shift, plus volunteer contact details shared only with the volunteer's consent. |
| **📋 Run the day** | Mark attendance, download the volunteer list as CSV, duplicate a listing, or cancel with a reason that every volunteer is told. |

<p align="center">
  <img src="docs/screenshots/ai-listing-writer.png" alt="The AI listing writer turns a rough note into a draft listing" width="49%">
  <img src="docs/screenshots/signed-up.png" alt="Confirmation page with calendar buttons" width="49%">
</p>

### 🛡️ For admins
An admin verifies every organisation before its listings go live. Admins can also suspend users, handle reported listings, manage categories, and check the audit log and email log.

---

## 🗺️ How it all fits together

<p align="center"><img src="docs/architecture.gif" alt="Animated architecture: a request travels from the volunteer's browser through AI search, Gemini and PostgreSQL, then sign-up, notifications and Resend; organisations use the AI listing writer and admins verify organisations" width="900"></p>

Seven steps: **ask** in your own words → **Gemini** turns them into filters → **search** live listings → **sign up** with a locked, atomic booking → **confirmation** by email and calendar → **organisations** draft listings with AI → **admins** verify every organisation.

## 🧠 How the AI works

```mermaid
flowchart LR
    A["🗣️ 'Free Sunday morning<br/>near Petone, love animals'"] --> B["Gemini<br/>structured output"]
    B --> C{"Validate<br/>dates · places · causes"}
    C --> D["Search the live<br/>database"]
    D --> E["✅ Real opportunities<br/>with reasons"]
    B -. "no key / error" .-> F["Offline rule-based<br/>interpreter"]
    F --> C
```

- **The AI never invents an opportunity.** It only turns your words into filters, and every result comes from the database.
- **Validated, not trusted.** The AI's output is checked before it's used: dates are kept in range, places are resolved against a gazetteer of NZ towns and suburbs, and causes must be categories we actually have.
- **It keeps working without AI.** With no API key, or if Gemini fails, a built-in parser handles phrases like "tomorrow 10am–2pm", "weekends" and "near Lower Hutt". The app never breaks because the AI is unavailable.
- **The conversation remembers.** Follow-ups like *"only weekends"* refine your previous search instead of starting over.

## 🔒 Built to be trusted

**🎯 It can't be overbooked.** A place is claimed with one atomic SQL statement that only succeeds while places remain:
```sql
UPDATE shift SET confirmed_count = confirmed_count + 1
WHERE id = ? AND status = 'open' AND confirmed_count < required_volunteers
```
PostgreSQL locks the row, so when six people race for the last spot, exactly one gets it. A test runs that race with six threads. Two more database rules back it up: a check constraint (`confirmed_count <= required_volunteers`) and a partial unique index that blocks double sign-ups.

**🇳🇿 Privacy that follows the Privacy Act 2020.** Phone numbers and emergency contacts are shared only when the volunteer ticks a box. Volunteers can download all their data or delete their account at any time.

**📬 Reliable emails.** Emails are sent only after the database saves the change. If sending fails, the sign-up still stands; the failure is logged so the email can be sent again later.

**🧱 Defence in depth.** CSRF protection, a rate-limited voice endpoint, role-based access, email verification, and an audit log of admin actions.

---

## 🎨 Designed for Aotearoa

Our "Coast to bush" design draws on New Zealand colours: **pounamu** green, **kōwhai** gold, **pōhutukawa** red, and the deep blue of the night sky. The home page shows the Southern Cross over mountains, bush and sea.

Places, dates and times are all New Zealand ones, set to Pacific/Auckland time. Te reo Māori place names such as Pōneke and Ōtautahi are spelled correctly, and the voice transcriber is told to keep them that way.

<p align="center">
  <img src="docs/screenshots/browse.png" alt="Find opportunities: what, where and when filters in a sidebar, with cause chips" width="49%">
  <img src="docs/screenshots/detail.png" alt="Opportunity details: place, dates and places left" width="49%">
</p>

---

## 🏗️ Under the hood

| Layer | What we used |
|---|---|
| **Backend** | Python 3.12 · Django 5 · a service layer for capacity, search and the AI pipeline |
| **Database** | PostgreSQL: constraints, a partial unique index, atomic conditional updates and distance search in SQL |
| **AI** | Google Gemini via `google-genai` for structured search, listing drafts and voice transcription |
| **Email** | Resend, with idempotent sending and an email log in the admin area |
| **Frontend** | Server-rendered HTML, one CSS file and small progressive JavaScript, so it works on any phone, even with JavaScript off |
| **API** | A JSON API for opportunities, sign-ups, the dashboard and AI search, ready for a mobile app |
| **Deploy** | Render Blueprint (`render.yaml`) with gunicorn, whitenoise and managed Postgres |
| **Quality** | 53 automated tests covering sign-up races, cancellations, AI parsing, privacy, voice and page flows |

The full design, including the capacity guarantee and the AI pipeline, is in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## 🚀 Run it locally

You need **Python 3.12** and **PostgreSQL**.

```bash
python -m venv .venv
.venv\Scripts\activate               # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env               # Windows   (Mac/Linux: cp .env.example .env)
```

Open `.env` and fill in `DB_USER`, `DB_PASSWORD` and `DEMO_PASSWORD` (any password of at least 10 characters, used for the demo accounts). Then:

```bash
createdb -U postgres volunteer_connect
python manage.py migrate
python manage.py seed_demo          # fictional organisations, opportunities and people
python manage.py runserver
```

Open **http://localhost:8000**. Demo accounts (all use your `DEMO_PASSWORD`):

| Email | Role |
|---|---|
| `volunteer@volunteer.test` | Volunteer |
| `org@volunteer.test` | Organisation |
| `admin@volunteer.test` | Admin |

### Optional keys
Everything works without these keys. Add them to `.env` to switch on the real services.

| Key | Turns on | Without it |
|---|---|---|
| `GEMINI_API_KEY` | Gemini search, the AI listing writer and voice transcription | Built-in rule-based AI, and the browser's own dictation |
| `RESEND_API_KEY` | Real emails | Emails are logged in the admin area instead |
| `GOOGLE_MAPS_API_KEY` | Finding any NZ address | A built-in list of NZ towns and suburbs |

### Tests
```bash
python manage.py test --noinput
```

### Deploy
The repo includes a Render Blueprint. Connect it in Render, then set `DEMO_PASSWORD`, `GEMINI_API_KEY` and the other keys as environment variables. Keep the web service and the database in the same region.

---

## 🛣️ What's next

- 🤝 **Pilot** with volunteer centres in Wellington and the Hutt, starting with three organisations
- 🗣️ **Test with real volunteers and coordinators**, and let what they tell us shape the next version
- 💬 **Text message reminders** the day before a shift
- 👥 **Team sign-ups** for workplaces and schools
- ⏱️ **A record of volunteering hours** that people can share with employers and schools

---

<div align="center">

Made with aroha by **Simran & Himanshu** 🇳🇿

*He waka eke noa: we're all in this together.*

</div>
