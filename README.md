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
