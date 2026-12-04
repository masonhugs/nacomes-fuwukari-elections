# NACOMES FUWUKARI Elections

A full-stack development implementation based on the supplied FUWUKARI NAECO logo and election UI/UX reference. The frontend uses React/Vite, the API uses Flask, and PostgreSQL is the intended database. The interface follows the supplied navy/white/gold institutional portal style and dashboard/ballot composition.

> **Important deployment warning:** This repository is a working development foundation, not certified election software. Do not use it for a binding or contested election until the security, privacy, accessibility, recovery, audit, load and independent election-integrity reviews in `docs/PRODUCTION-CHECKLIST.md` have been completed. In particular, the app-level separation of participation and anonymous ballots reduces direct linkage but does not by itself provide cryptographic end-to-end anonymity against timing correlation, database administrators, backups or infrastructure logs.

## Included

- Separate student and ELCOM login routes and UI portals.
- Preloaded student-register validation and one-account-per-student registration.
- Argon2 password hashing and JWT role claims.
- Election and configurable position models.
- Candidate application/review API and approved-candidate display.
- One-page multi-position ballot UI.
- Atomic ballot + participation transaction and unique voter/election constraint.
- Anonymous ballot tables that do not contain student IDs; participation table does not contain ballot IDs.
- Server-side election status/time checks and candidate validation.
- Reproducible vote aggregation from immutable-intent ballot records.
- Participation monitoring without candidate totals during active voting.
- Results verification/publication endpoints and append-only audit design.
- CSV student-register import, search, sample data and Docker Compose.

## Easy hosting (no commands, free)

The whole system is one app (website + API in one address). You only need two free accounts and one copied link.

1. **GitHub**: create a private repository and upload this folder (use "Add file → Upload files").
2. **Neon** (neon.tech): sign up, create a project, and copy the **connection string** (it starts with `postgresql://`).
3. **Render** (render.com): choose **New → Blueprint**, connect your GitHub repository, and paste the connection string when asked for `DATABASE_URL`. Press **Apply**. The first build takes a few minutes.
4. Open your new Render address (like `https://nacomes-elections.onrender.com`). The first screen is **First-time setup**: create the Super Admin email and password. Do this right away.
5. Done. From there everything is done inside the website: upload voters, add candidates, set the voting time, start voting.

Everything else is automatic: database tables, secret keys, ballot protection, the countdown that closes the election, candidate photos (stored in the database), and keeping the free server awake while an election is open.

Starting fresh: the old test database is kept in `backend/legacy-data/`. To bring it into a new PostgreSQL database, move it to `backend/instance/election-dev.db` before the first deploy.

## Run locally (developers)

Requirements: Docker Desktop / Docker Engine with Compose, or Python 3.12, Node 22 and PostgreSQL 16.

1. Copy environment template and replace secrets:

   ```bash
   cp backend/.env.example backend/.env
   ```

2. Start services:

   ```bash
   docker compose up --build
   ```

3. Tables are now created automatically on startup, and any existing data is kept. (`flask --app run.py init-db` still works but is no longer needed.)

4. Create the first admin (the super admin) once, from a trusted computer. The password needs at least 6 characters:

   ```bash
   curl -X POST http://localhost:5000/api/admin/bootstrap \
     -H 'Content-Type: application/json' \
     -d '{"email":"elcom@example.edu","password":"choose-a-password"}'
   ```

   This closes automatically after the first admin exists. Set `FRONTEND_URL` in `.env` to the public address of the frontend so invitation links point to the right place.

5. Open `http://localhost:5173` (student and admin portals are switchable on the sign-in screen). API health: `http://localhost:5000/api/health`.

## Student register CSV

Upload an Excel (`.xlsx`) or CSV file from the ELCOM **Voters** screen. The first row must have headings `school_id, full_name, department, level` (variants such as "Matric Number" or "Name" are recognised). A sample is in `sample-data/sample-student-register.csv`.

## Initial election setup

Create an election with the protected API as Super Admin or Chairman:

```bash
curl -X POST http://localhost:5000/api/admin/elections \
 -H 'Authorization: Bearer ADMIN_TOKEN' -H 'Content-Type: application/json' \
 -d '{"title":"NACOMES FUWUKARI Election 2026","positions":["President","Vice President","Secretary General","Financial Secretary","Public Relations Officer"],"voting_opens":"2026-12-10T09:00:00+01:00","voting_closes":"2026-12-10T16:00:00+01:00"}'
```

Candidate records can then be created and reviewed using `/api/admin/candidates` and `/api/admin/candidates/{id}/review`. See `docs/API.md`.

## Security notes

- Never use the sample credentials or Compose database password outside local development.
- Set `SECRET_KEY`, `JWT_SECRET`, database credentials and CORS origins securely.
- Terminate TLS at a trusted reverse proxy; set secure cookie/session policies if moving from bearer tokens to cookies.
- Run database migrations, least-privilege DB roles, backups, restore drills, rate-limit storage and monitoring in production.
- The append-only protection for ballots and the audit log (`docs/ballot-integrity.sql`) is now applied automatically on PostgreSQL at startup (set `AUTO_APPLY_INTEGRITY=0` to disable). For stricter setups, run the SQL yourself with a separate owner account and disable the auto-apply.
- The included role checks are a baseline. Verify every endpoint and workflow against the final role/permission matrix before use.

## Design assets

- `frontend/public/naeco-logo.jpg`: supplied logo reference used in the sign-in experience and header.
- `docs/uiux-reference.png`: supplied UI/UX reference for visual comparison.
- `docs/naeco-logo-reference.jpg`: original logo reference copy.

## ELCOM announcements

ELCOM officers (Super Admin, Chairman, Secretary and Election Officer) can open **Student Updates** in the administrator sidebar, write an update title and message, and publish it. Published updates are shown in the **Official ELCOM Updates** section on each authenticated student's Home dashboard. Students can read updates but cannot publish or alter them. Each publication is attributed to the ELCOM account and written to the audit log. For an existing database, apply `docs/announcement-feature-migration.sql` once before restarting the updated application.


## Inviting other admins

Only the super admin can add admins, by invitation:

1. Log in as super admin and open **Admins** in the navigation.
2. Enter the new admin's email, choose a role and press **Create invite link**.
3. Copy the link (or use **Share on WhatsApp**) and send it to that person. The link is shown only once.
4. They open it, see their email already filled in, choose a password (6 characters or more) and press **Create account**. Then they log in at **ELCOM Admin**.

Each link works once, expires after 48 hours, and only the newest link for an email works. A pending invite can be revoked on the Admins page. The account's email always comes from the invitation, never from what the invitee types.


## Automatic election timer and results

1. Log in as Super Admin or Chairman and open **Election Control**.
2. Enter the voting duration (hours and minutes) and press **Start voting now**. A live countdown appears for students (Home and Vote pages) and admins.
3. When the countdown reaches zero the election **closes by itself** (a background check runs every few seconds, and every API request also checks, so it closes even if no one is online). No ballot is accepted after closing.
4. Open **Results**: the tally appears automatically, grouped by position with winners/ties highlighted, plus a **Download PDF** button. The PDF is marked *Provisional* until ELCOM verifies and publishes.
5. You can **Extend**, **Suspend/Resume** or **End voting now** from Election Control.

Set `SUPER_ADMIN_EMAIL` and `SUPER_ADMIN_PASSWORD` in `backend/.env` to create the first super admin automatically on first start (only when no admin exists).

## Yearly admin changeover

Super admin → **Admins**:
- **Start new term**: deactivates every admin except you in one click (access ends immediately, even for logged-in sessions).
- **Invite a Whole Committee**: paste all new emails, pick a role, get one-time links for everyone.
- **Make super admin** hands your role to someone else (you are logged out). **Remove / Reactivate** and role changes are available per admin.
- Admins are deactivated rather than deleted so the audit trail stays intact. The system always keeps at least one active super admin.


## Moving the existing SQLite data to PostgreSQL (automatic)

Nothing to run. When the backend starts against PostgreSQL it automatically copies `backend/instance/election-dev.db` (or the file named in `SQLITE_SOURCE`) into the database **if the database is empty**. After the first copy, later restarts skip it, and it never overwrites existing data. Set `AUTO_MIGRATE_SQLITE=0` to turn it off.

The manual version is still available: `python scripts/sqlite_to_postgres.py --source instance/election-dev.db --target "postgresql://..." [--force]`.

## What runs automatically at startup

Generate secret keys (kept in the database) · create missing tables · copy the SQLite data into an empty PostgreSQL database · apply the ballot/audit protection triggers · create the first super admin from `SUPER_ADMIN_EMAIL`/`SUPER_ADMIN_PASSWORD` if none exists · start the background timer that closes elections at zero.

## Running an election (checklist)

1. **Voters**: upload the Excel/CSV register. Students then create their own accounts with their School ID.
2. **Election Control**: create the election and positions.
3. **Candidates**: add candidates (School ID, position, manifesto), upload photos, approve them.
4. **Student Updates**: post announcements.
5. **Election Control**: set the duration and start voting. It closes automatically.
6. **Results**: view results, download the PDF, then send for verification, verify and publish from Election Control. Students see published results in their portal.
7. Students who forget their password: **Voters → Reset account**, then they register again.
