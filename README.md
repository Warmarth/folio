# Folio

Folio is a Flask API for a developer-learning platform. It supports learner and mentor profiles, mentor and learner relationships, coding exercises, and AI-assisted evaluation of exercise submissions.

## Features

- Account registration and login with JWT authentication.
- Learner and mentor profiles, with optional profile image uploads.
- Exercise creation and browsing, including mentor-created exercises.
- Exercise submissions evaluated with Groq, with experience points awarded for successful work.
- Mentor requests and relationship management.
- A playground subscription, priced by the admin. Exercises stay free.
- Video courses that mentors sell, with their share paid to their own bank account by Paystack.
- Postgres (such as Neon) when `DATABASE_URL` is set, SQLite for local development; optional Cloudflare R2 storage for uploaded images.

## Languages

Exercises can be written in Go, Python, JavaScript, TypeScript and SQL today. SQL runs on the API server
itself, in a throwaway SQLite database for each run, so it needs no code runner.

In the SQL playground, learners first run their tables to see them, then write a query and see its result.
They can also upload a CSV file of up to 1,000 rows: the website turns it into SQL, and nothing is kept on
the server.

To set an SQL exercise, a mentor opens Exercises and presses "New SQL exercise".
The steps are in [Using SQL in Folio](docs/sql.md).

Coming next:

- C#
- Ruby
- Dart
- PHP

## Requirements

- Python 3.13 or later
- A Groq API key for AI exercise evaluation
- Cloudflare R2 credentials only if you use remote image uploads

`backend/requirements.txt` lists only the packages needed to run the API; pip installs their supporting dependencies automatically. Development and load-testing tools are not included in the Docker image.

## Configure

From the repository root, create `backend/.env`:

```env
SECRET_KEY=replace-with-a-long-random-secret
JWT_SECRET_KEY=replace-with-a-different-long-random-secret
GROQ_API_KEY=your-groq-api-key

# Code runner (https://github.com/Warmarth/runner): needed to run and grade code
RUNNER_URL=http://127.0.0.1:5001
RUNNER_API_KEY=the-same-value-as-in-the-runner

# Who may open /admin, separated by commas. Each one sets a password from an emailed link,
# so BREVO_API_KEY and EMAIL_FROM are needed too. Learners and mentors sign in elsewhere.
ADMIN_EMAILS=you@example.com

# Optional: required for Cloudflare R2 image uploads
R2_ACCOUNT_ID=your-account-id
R2_ACCESS_KEY_ID=your-access-key
R2_SECRET_ACCESS_KEY=your-secret-key
R2_BUCKET_NAME=your-bucket
R2_PUBLIC_URL=https://your-public-bucket-url

# Optional: paid content (see "Paid content" below)
PAYSTACK_SECRET_KEY=sk_test_your-key
COURSES_BUCKET_NAME=folio-courses
```

The local SQLite database is created at `backend/instance/app.db` when the API starts. Keep `.env` private and use distinct random values for the secret keys.

To run the API together with the frontend, code runner and editor checks, see [docs/setup.md](docs/setup.md).

## Paid content

New to this? Read [How payments work](docs/payments.md) first: it is written for the owner, without code.

Everything here is off until it is set up, and the playgrounds stay free until an admin sets a price.

**How it works**

- **Playgrounds:** an admin sets a price for 30 days under `/admin`, Payments. Learners without a
  subscription are then locked out of the code, web and SQL playgrounds. It does not renew by itself;
  paying early adds 30 days. Mentors never pay. The web playground runs entirely in the browser, so its
  lock only hides the page; the other two are also locked in the API.
- **Courses:** a mentor makes a course, uploads videos, adds a bank account and publishes. A course costs
  0, or from 500 naira. Learners pay once and keep it, even if the mentor hides it later.
- **Who gets what:** Folio keeps a percentage of each course sale (10 unless an admin changes it) and
  Paystack sends the rest to the mentor. Paystack's fee comes out of Folio's share.
- **Refunds:** make them in the Paystack dashboard. Folio does not take access away by itself.

**Where things are kept**

- Prices, course titles and payments are in the main database. They are small, so no second one is needed.
- Videos are in a private R2 bucket of their own. They go straight between the browser and R2 with signed
  links that expire: 6 hours to upload, 4 hours to watch. Someone who can watch a video can still record
  it or share its link until it expires.
- Mentors' account numbers are kept by Paystack. Folio keeps the bank, the name and the last 4 digits.
- Folio never sees card details. It counts a payment only after asking Paystack about it, so a made-up
  "paid" message does nothing.

**Limits:** MP4 or WebM, 1 GB for each video, 3 GB for each mentor, and 9 GB in total to stay within R2's
free 10 GB. Change the total with `COURSES_MAX_GB`.

**Setting it up**

1. In Paystack, copy the secret key (start with the test one) into `PAYSTACK_SECRET_KEY`.
2. In Paystack, set the webhook address to `https://your-api-address/api/billing/webhook`.
3. In Cloudflare R2, create a bucket, leave public access **off**, and put its name in `COURSES_BUCKET_NAME`.
   The R2 API token must be allowed to read and write this bucket too.
4. In that bucket's settings, add this CORS policy with your website's address:

   ```json
   [
     {
       "AllowedOrigins": ["https://folio-frontend-chi.vercel.app"],
       "AllowedMethods": ["GET", "PUT"],
       "AllowedHeaders": ["content-type"]
     }
   ]
   ```
5. Buy something with a Paystack test card, then swap in the live key. Mentors who added a bank account
   in test mode must save it again after the swap.

## Monitoring

Not built yet. [Watching over Folio: a plan](docs/monitoring.md) explains how the admin area could show data going
out, spikes and attacks without slowing Folio down, and what to use until then.

## Run locally

In PowerShell, from the repository root:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

The API listens at `http://127.0.0.1:5000`. Its root endpoint, `GET /api/`, returns a welcome response.

## Run with Docker

From `backend/`:

```powershell
docker compose up --build
```

Docker Compose reads `backend/.env` and persists SQLite data in `backend/instance/`. Rebuild after changing dependencies with `docker compose build`, then start the API with `docker compose up`.

## Authentication

Register or log in to receive a JWT:

```http
POST /auth/register
Content-Type: application/json

{"email":"ada@example.com","password":"a-strong-password"}
```

```http
POST /auth/login
Content-Type: application/json

{"email":"ada@example.com","password":"a-strong-password"}
```

Include the returned token on protected endpoints:

```http
Authorization: Bearer <access_token>
```

## Main API routes

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/auth/register` | Register an account |
| `POST` | `/auth/login` | Log in and receive a token |
| `GET` | `/api/` | API welcome response |
| `POST` | `/api/create_profile` | Create the current user's learner profile |
| `POST` | `/api/mentors_create_profile` | Create the current user's mentor profile |
| `GET` | `/api/profile` | Get the current user's profile |
| `GET` | `/api/all_profile` | List learner profiles |
| `GET` | `/api/all_mentors` | List mentor profiles |
| `POST` | `/api/exercises/create_exercise` | Create an exercise |
| `GET` | `/api/exercises/all_exercise` | List exercises |
| `POST` | `/api/submit/post_exercise/<exercise_id>` | Submit an exercise answer |
| `GET` | `/api/submit/submitted_exercise/<exercise_id>` | Get a submission |
| `POST` | `/api/mentor/<mentor_user_id>/request` | Request a mentor relationship |
| `PATCH` | `/api/mentor/<learner_id>/accept` | Accept a mentor request |
| `PATCH` | `/api/mentor/<learner_id>/decline` | Decline a mentor request |
| `GET`, `POST` | `/api/billing/playground` | See the playground subscription, or start paying for it |
| `POST` | `/api/billing/check/<payment_id>` | Find out whether a payment arrived |
| `POST` | `/api/billing/webhook` | Called by Paystack |
| `GET` | `/api/courses`, `/api/courses/<id>` | Find courses |
| `POST` | `/api/courses/<id>/pay` | Start buying a course |
| `GET` | `/api/courses/<id>/lessons/<id>/video` | Get a link to watch a lesson |
| `GET`, `POST` | `/api/courses/mine` | A mentor's courses, or a new one |
| `PATCH`, `DELETE` | `/api/courses/mine/<id>` | Change, publish, hide or delete a course |
| `POST` | `/api/courses/mine/<id>/lessons` | Add a lesson and get its upload link |
| `PUT` | `/api/courses/payout` | Set the bank account a mentor is paid into |
| `GET`, `PUT` | `/api/admin/billing` | Prices and payments, for admins |

Protected endpoints require a JWT. Profile and exercise lists support `page` and `per_page` query parameters; the maximum page size is 50.

## Exercise submission

Create an exercise with a title, description, and difficulty level:

```json
{
  "title": "Build a Flask route",
  "description": "Create a route that returns JSON.",
  "level": "easy"
}
```

Submit an answer as JSON:

```json
{"answer":"My solution and explanation."}
```

AI evaluation requires `GROQ_API_KEY`. The API awards experience points based on exercise difficulty when a submission is successful.
