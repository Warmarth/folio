# Folio API

The Folio API is a Flask application for a practical developer-learning platform. It handles account authentication, learner profiles, exercises, and AI-assisted exercise submissions. The companion Next.js application lives in [`../frontend/my-app`](../frontend/my-app).

## Features

- Registration and login with bcrypt password hashing and JWT access tokens.
- Create, view, update, and delete learner profiles, including optional image uploads.
- Create, list, view, update, and delete exercises.
- Difficulty-based XP for exercises.
- AI-assisted submission evaluation with Groq.
- Postgres (such as Neon) when `DATABASE_URL` is set, SQLite on your own computer.

## Requirements

- Python 3.13 or later
- A Groq API key for exercise evaluation

## Configuration

Create `backend/.env`:

```env
SECRET_KEY=replace-with-a-long-random-secret
JWT_SECRET_KEY=replace-with-a-different-long-random-secret
GROQ_API_KEY=your-groq-api-key
# On your own computer only: a model from `ollama list`, used instead of Groq
# OLLAMA_MODEL=llama3.2

# Code runner (https://github.com/Warmarth/runner): needed to run and grade code
RUNNER_URL=http://127.0.0.1:5001
RUNNER_API_KEY=the-same-value-as-in-the-runner

# Postgres, such as Neon. Leave it out on your own computer to use a local SQLite file.
DATABASE_URL=postgresql://user:password@host/database?sslmode=require

# Forgot password: an API key from Brevo, and a sender that is verified there
BREVO_API_KEY=your-brevo-api-key
EMAIL_FROM=Folio <you@example.com>
# Monthly language report: where it is emailed, and a long random secret that the timer sends
REPORT_EMAIL=you@example.com
TASK_KEY=another-long-random-secret
# The website that reset links open. Leave it out for the live site.
FRONTEND_URL=http://localhost:3000
```

`GROQ_API_KEY` is needed only when submitting exercises for AI evaluation. Tables are created automatically on startup. Without `DATABASE_URL`, the data is kept in `backend/instance/app.db`.

On Render, set `DATABASE_URL`: local files there are deleted on every restart and deploy. Without `BREVO_API_KEY` and `EMAIL_FROM`, everything works except forgot password.

## Run locally

From this directory:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

For auto-reload and the debugger, set `FLASK_DEBUG=1` first (PowerShell: `$env:FLASK_DEBUG=1`). Debug mode only accepts connections from your own computer; never use it on a server.

To run all four parts of Folio together, see [`../docs/setup.md`](../docs/setup.md).

The server listens at `http://127.0.0.1:5000`. To use the frontend, set its `NEXT_PUBLIC_API_URL` to that address and run it on port 3000.

## Run with Docker

From this directory:

```powershell
docker compose up --build
```

Docker reads `.env` and mounts `instance/` so local SQLite data persists.

## Authentication

Register and log in to receive a token:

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

Send the returned token with protected requests:

```http
Authorization: Bearer <access_token>
```

## API endpoints

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | No | Register an account |
| `POST` | `/auth/login` | No | Log in and receive a JWT |
| `POST` | `/auth/forgot-password` | No | Email a reset link: `{"email"}`. The answer is the same whether or not the account exists |
| `POST` | `/auth/reset-password` | No | Set a new password: `{"token", "password"}`. A link works once, for an hour |
| `GET` | `/health` | No | Says the server is awake |
| `GET`, `POST` | `/tasks/language-report` | `X-Task-Key` header, or password | Email this month's language report, once a month |
| `GET` | `/api/` | No | API welcome response |
| `POST` | `/api/create_profile` | Yes | Create the current user's profile |
| `GET` | `/api/profile` | Yes | Get the current user's profile |
| `GET` | `/api/all_profile` | Yes | List profiles |
| `GET` | `/api/all_profile/<profile_id>` | Yes | Get one profile |
| `PUT`, `PATCH` | `/api/edit_profile` | Yes | Update the current user's profile |
| `DELETE` | `/api/delete_user` | Yes | Delete the current user's profile |
| `POST` | `/api/exercises/create_exercise` | Yes | Create an exercise |
| `GET` | `/api/exercises/all_exercise` | Yes | List exercises |
| `GET` | `/api/exercises/all_exercise/<exercise_id>` | Yes | Get one exercise |
| `PUT`, `PATCH` | `/api/exercises/all_exercise/<exercise_id>/update` | Yes | Update an exercise you created |
| `DELETE` | `/api/exercises/all_exercise/<exercise_id>/delete` | Yes | Delete an exercise you created |
| `POST` | `/api/submit/post_exercise/<exercise_id>` | Yes | Submit an answer for evaluation |
| `GET` | `/api/submit/submitted_exrecise/<exercise_id>` | Yes | Get a completed submission |

Profile and exercise listings support `page` and `per_page` query parameters; `per_page` is capped at 50. Profile image uploads must be image files no larger than 2 MB.

## Tests in code exercises

`test_mode` says how an exercise's tests work:

| `test_mode` | `stdin` | `expected_output` |
| --- | --- | --- |
| `program` (default) | Typed into the program | What it should print |
| `function` | A call in the exercise's language: `add_all([1, 2, 3])` | What it should return: `6` |

| `page` | No tests | |
| `react` | No tests | |

`page` (HTML, CSS and JavaScript) and `react` are web exercises. `starter_code` and `answer` then hold the files as JSON text, `{"index.html": "...", "style.css": "..."}`, with at most 10 files and 16,000 characters. They run only in the browser. The AI reads the files and passes or fails them, and the mentor opens the page to review it.

In `function` mode learners write only the function: no reading input, no printing. Write lists as `[1, 2]` and yes/no as `true` or `false` in every language. The expected value is never sent to the runner.

`POST /api/exercises/try_tests` runs a mentor's tests on their own solution without saving: `{"language", "test_mode", "test_cases", "code"}`.

## Exercise payloads

Create an exercise:

```json
{
  "title": "Build a Flask route",
  "description": "Create a route that returns JSON.",
  "level": "easy"
}
```

| Level | XP |
| --- | ---: |
| `easy` | 2 |
| `medium` | 3 |
| `hard` | 5 |
| `expert` | 7 |
| `possible` | 9 |

Submit an answer:

```json
{"answer":"My solution and explanation."}
```

Completed submissions receive the exercise XP; unsuccessful submissions receive `0`. Every graded attempt is saved separately. A user cannot submit an exercise again after completing it.

## Project layout

```text
backend/
├── app/
│   ├── auth/              # Registration and login routes
│   ├── eveluator/         # Groq evaluation integration
│   ├── routes/            # Profile, exercise, and submission routes
│   ├── database.py        # SQLAlchemy setup
│   └── models.py          # Database models
├── instance/              # Local SQLite database
├── compose.yaml
├── Dockerfile
├── requirements.txt
└── run.py                 # Development server entry point
```

## Monthly language report

Once a month, Folio can email you which languages people are learning (PYPL) and writing (GitHub Innovation Graph), and which to add next. A free timer such as [cron-job.org](https://cron-job.org) starts it:

1. Set `REPORT_EMAIL` and `TASK_KEY`.
2. Create a job that calls `/tasks/language-report` with the same secret, either in a header named `X-Task-Key` or as the password of its HTTP login (any username).
3. Let it call three times, five minutes apart, on one day of the month. The first call may only wake a sleeping server. One email is sent.

## Tests

```sh
pip install pytest
python -m pytest
```
