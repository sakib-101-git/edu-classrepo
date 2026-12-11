# EDU ClassRepo

Course materials hub for East Delta University students. Students browse every
course, enroll in theirs, share notes and slides, and make assignment cover
pages. Admins review each upload before it goes live.

**Live:** [edu-class-repo-pi.vercel.app](https://edu-class-repo-pi.vercel.app)

## Features

- **Accounts for EDU students only.** Registration is limited to `@eastdelta.edu.bd`
  addresses and confirmed with a 6-digit code sent by email.
- **Forgot password and change password.** Reset by emailed code; changing or
  resetting a password signs out every other device.
- **Course browser.** Search by code or title, open a course by its code
  (`/course/cse-111`), enroll and unenroll, see your courses under My Courses.
- **Study materials.** Upload PDF, Word, PowerPoint or images (up to 50 MB),
  tagged with the faculty member who taught it. Filter a course's files by faculty.
- **Moderation.** Student uploads stay pending (visible to the uploader with a
  "Pending" badge) until an admin approves them. Admin uploads go live at once.
  Admins approve, reject, rename or delete; students can delete their own.
- **Admin panel.** Pending approvals queue and course management in the app, plus
  Django's admin site at `/admin/` for departments, faculty, courses and users.
- **Cover page generator.** Fills an assignment cover page from your profile and
  downloads it as a PDF, all in the browser.
- **Profile.** Profile picture upload and account details.

## Stack

| Layer    | Technology |
|----------|------------|
| Frontend | Next.js 16, React 19, Tailwind CSS v4, shadcn/ui (Base UI), Zustand |
| Backend  | Django 6, Django REST Framework, Gunicorn |
| Database | PostgreSQL (Supabase in production) |
| Auth     | JWT access tokens (15 min) + rotating single-use refresh tokens (7 days), email OTP |
| Email    | Brevo HTTPS API (SMTP and console also supported) |
| Files    | Cloudflare R2 (S3-compatible) |
| Hosting  | Vercel (frontend), Render (backend, Docker) |

## Project layout

```
backend/                 Django API
  config/                settings, URLs, WSGI
  apps/accounts/         users, JWT auth, OTP, password reset, profile picture
  apps/academics/        departments, faculty, courses, enrollment
  apps/materials/        uploads, moderation, R2 storage
  apps/common/           error format, pagination, Brevo email backend, deploy checks
  render.yaml            Render Blueprint
  .env.example           every backend setting, documented
frontend/                Next.js app (App Router)
  app/                   pages: login, register, verify-email, forgot-password,
                         dashboard, course/[courseId], my-courses, cover-page,
                         settings, admin
  lib/api.ts             typed API client with automatic token refresh
  .env.example           NEXT_PUBLIC_API_URL
```

## Run it locally

You need Python 3.12+, Node 20+ and PostgreSQL.

### 1. Database

```bash
createdb classrepo    # or use a Supabase project's session-pooler URL
```

### 2. Backend (http://localhost:8000)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then edit DATABASE_URL and the admin email/password
python manage.py migrate
python manage.py seed_data  # creates the admin account(s) from .env
python manage.py runserver
```

With no email settings, verification and reset codes are printed in the
`runserver` terminal, so you can register without any email account.

Add departments, faculty and courses at http://localhost:8000/admin/ (sign in
with the admin account). They are never auto-seeded, so edits there survive
every deploy.

### 3. Frontend (http://localhost:3000)

```bash
cd frontend
cp .env.example .env.local  # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev
```

### Tests

```bash
cd backend
python manage.py test
```

The tests need a PostgreSQL server (Django creates and drops a `test_` database
next to the one in `DATABASE_URL`). GitHub Actions runs them, plus a frontend
typecheck and production build, on every push and pull request
(`.github/workflows/ci.yml`).

## Deploy

### Backend on Render

1. In Render choose **New > Blueprint**, pick this repository and set the
   Blueprint file path to `backend/render.yaml`.
   (Already have a service? Point it at the `backend/Dockerfile` and copy the
   variables below into its Environment tab.)
2. Fill in the values Render asks for:

   | Variable | What to put |
   |----------|-------------|
   | `DATABASE_URL` | Supabase **session pooler** connection string (IPv4) |
   | `CORS_ALLOWED_ORIGINS` | your Vercel URL, e.g. `https://edu-class-repo-pi.vercel.app` |
   | `ADMIN_EMAIL_1`, `ADMIN_PASSWORD_1`, `ADMIN_NAME_1` | the admin account created on first boot (required) |
   | `BREVO_API_KEY` | Brevo > SMTP & API > API keys |
   | `MAIL_FROM` | a sender address verified in Brevo |
   | `R2_ENDPOINT`, `R2_ACCESS_KEY`, `R2_SECRET_KEY`, `R2_BUCKET`, `R2_PUBLIC_URL` | from your Cloudflare R2 bucket |

   `SECRET_KEY` and `JWT_SECRET` are generated by Render. `ALLOWED_HOSTS` is
   filled in automatically from Render's hostname; add a custom domain to it if
   you use one.
3. Every boot runs `migrate`, then `seed_data` (creates missing admins, never
   changes existing ones), then Gunicorn. The boot stops with a clear message
   if `ADMIN_EMAIL_1`/`ADMIN_PASSWORD_1` are missing.
4. Check `https://<your-service>.onrender.com/api/health` returns `{"status": "ok"}`.
   Missing email or R2 settings show up as warnings in the deploy log.

**Why Brevo and not Gmail SMTP:** Render's free plan blocks outbound SMTP ports,
so SMTP mail never leaves the server. Brevo's free tier (300 emails a day) sends
over HTTPS. On a paid host you can set `EMAIL_PROVIDER=smtp` with
`MAIL_USERNAME`/`MAIL_PASSWORD` instead.

### Frontend on Vercel

1. Import the repository and set **Root Directory** to `frontend`.
2. Add `NEXT_PUBLIC_API_URL` = your Render URL (no trailing slash).
3. Deploy, then make sure that Vercel URL is in the backend's `CORS_ALLOWED_ORIGINS`.

### Moving data from the old Spring Boot tables

If the old Java/Flyway tables are still in the same database, copy the catalog
and materials across once, by hand:

```bash
python manage.py import_legacy_data --dry-run
python manage.py import_legacy_data
```

## API

All routes are under `/api/`. Errors are `{"detail": "message"}`; lists are
paginated as `{content, totalElements, totalPages, number, size}` with zero-based
`?page=` and `?size=`.

| Method | Path | Who |
|--------|------|-----|
| POST | `/auth/register`, `/auth/verify-email`, `/auth/resend-otp` | anyone |
| POST | `/auth/login`, `/auth/refresh`, `/auth/logout` | anyone |
| POST | `/auth/forgot-password`, `/auth/reset-password` | anyone |
| GET | `/users/me` | signed in |
| POST | `/users/me/profile-pic`, `/users/me/password` | signed in |
| GET | `/courses?search=&dept=`, `/courses/{id or code-slug}` | anyone |
| POST / DELETE | `/courses`, `/courses/{id}` | admin |
| GET | `/courses/enrolled` | signed in |
| POST / DELETE | `/courses/{id}/enroll` | signed in |
| GET | `/departments`, `/faculty?dept=`, `/faculty/{id}` | anyone |
| GET | `/materials/course/{courseId}?facultyId=` | anyone (approved), uploader (own pending), admin (all) |
| POST | `/materials/upload` | signed in |
| GET | `/materials/pending` | admin |
| PUT | `/materials/{id}/approve`, `/reject`, `/rename` | admin |
| DELETE | `/materials/{id}` | uploader or admin |
| GET | `/health` | anyone |

## Author

**Syed Nazmus Sakib** — [github.com/sakib-101-git](https://github.com/sakib-101-git)
