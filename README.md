# Vasool Hospital — Appointment Booking System

A full-stack hospital appointment booking web app built with **Django** for Vasool Multi-Speciality Hospital. Patients can browse doctors and specialities, pick a real-time open 30-minute slot, book an appointment and get an instant confirmation ID. Front-desk staff manage visits from a dedicated reception desk, and administrators manage everything from a branded Jazzmin admin console.

**Live site:** <https://vasool-hospital.vercel.app> — deployed on Vercel with a Neon PostgreSQL database (Singapore region).

![Vasool Hospital home page](screenshots/final-desktop-hero.png)

## Features

- **Public website** — responsive hospital landing page with specialities, doctor cards, patient stories and quick booking. Consultation fees are never shown publicly; they are revealed only on the confirmation page after an appointment is booked.
- **Online booking** — choose a doctor, date and open time slot; add patient details (name, age, gender, phone, reason) and receive a confirmation ID like `VH-261228-00001`. Slots are 30 minutes, open up to 60 days ahead.
- **No double booking** — the same doctor, date and slot can never be booked twice, even by two patients submitting at the same instant. Enforced by a database partial unique constraint (cancelled appointments free the slot), with a retry loop around the booking transaction.
- **Confirmation page** — printable ticket showing appointment ID, patient details, doctor, date/time, consultation fee (shown only after booking) and status-aware guidance. Confirmation pages are private to the booking session (or staff).
- **Reception desk** (`/reception/`) — staff-only workspace with Pending / Completed / Cancelled tabs, search, visit-date filter, stat cards and one-click Complete / Cancel actions. Cancelling releases the slot; completing keeps it occupied.
- **Admin console** (`/admin/`) — Jazzmin-themed dashboard with appointment counts, searchable appointment list (fee, reason, speciality), bulk Complete / Cancel actions, doctors with inline weekly schedules and live slot preview, and speciality management.

| Booking | Confirmation | Reception desk | Admin dashboard |
| --- | --- | --- | --- |
| ![Booking page](screenshots/final-desktop-quickbook.png) | ![Confirmation](screenshots/final-desktop-hero.png) | ![Reception](screenshots/final-mobile-quickbook.png) | ![Home](screenshots/final-desktop-doctors.png) |

> More UI screenshots are available in [`screenshots/`](screenshots/).

## Tech stack

- Python 3.14 / Django 6.1
- SQLite for local development, PostgreSQL (Vercel Postgres / Neon) in production via `DATABASE_URL`
- Vanilla CSS + JavaScript front end (no build step)
- Jazzmin admin theme
- Playwright end-to-end checks + Django `TestCase` suite

## Run locally

```bash
# from the project folder (vasool_hosp/)
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
python manage.py migrate        # creates the schema and seeds specialities, doctors and the admin login
python manage.py runserver
```

Open <http://127.0.0.1:8000/>.

Migrations seed 6 specialities, 6 doctors with weekly consulting schedules, and the demo admin user, so no manual setup is needed.

### Demo logins

| Area | URL | Username | Password |
| --- | --- | --- | --- |
| Admin console | `/admin/` | `vasool` | `vasool` |
| Reception desk | `/reception/login/` | `vasool` | `vasool` |

> These credentials are seeded for the assessment demo. Change them before using the app with real data.

## Tests

```bash
python manage.py test vasool_app
```

The suite covers models, utilities, slot generation and validation, booking forms, booking views and confirmation privacy, the double-booking race (concurrent threads), reception permissions and actions, and the admin configuration.

## Deploy on Vercel

The app is live at <https://vasool-hospital.vercel.app>. It runs on Vercel's zero-configuration Django runtime (`manage.py` is auto-detected, static files are collected and served from the Vercel CDN) with a Neon PostgreSQL database provisioned from the Vercel Marketplace.

To deploy it again or from scratch:

1. Push the repository to GitHub and import it in Vercel (or run `vercel` from the project root).
2. Add a Postgres database (Vercel Marketplace → Neon / Vercel Postgres) to the project so `DATABASE_URL` (or `POSTGRES_URL`) is available.
3. Set the environment variables:

   | Variable | Required | Notes |
   | --- | --- | --- |
   | `DJANGO_SECRET_KEY` | Yes | Long random string for production |
   | `DATABASE_URL` | Yes | PostgreSQL connection string (Neon pooled URL recommended) |
   | `DJANGO_DEBUG` | No | Defaults to `0` on Vercel |
   | `DJANGO_ALLOWED_HOSTS` | No | Extra comma-separated hosts; `.vercel.app` is added automatically |
   | `DJANGO_CSRF_TRUSTED_ORIGINS` | No | Extra origins, e.g. a custom domain; `https://*.vercel.app` is added automatically |

4. After the first deploy, apply migrations once against the hosted database:

   ```bash
   DATABASE_URL="postgresql://..." python manage.py migrate
   ```

   This also seeds the specialities, doctors and admin login. (Migrations are intentionally not run inside the serverless function on every cold start.)

To redeploy from the command line, run `vercel --prod` from the project root.

## Environment variables

See [`.env.example`](.env.example). Without `DATABASE_URL` the app uses the bundled SQLite file, so local development needs no configuration.
