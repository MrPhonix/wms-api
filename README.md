# WMS API (Django REST Framework)

Backend for the Warehouse Management System take-home. Frontend and main documentation (README, DESIGN, AI_USAGE): https://github.com/MrPhonix/wms-ui

## Requirements
- Python 3.12 (tested on 3.12.6)

## Local setup (Windows PowerShell)
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate --noinput
# set EVAL_* variables first (see .env.example)
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```
macOS/Linux: `python3.12 -m venv .venv && source .venv/bin/activate`, rest is the same.

## Environment variables
| Variable | Purpose | Default |
|---|---|---|
| `SQLITE_PATH` | SQLite file path (local) | `db.sqlite3` |
| `DATABASE_URL` | Postgres URL (hosted); overrides SQLite | unset |
| `SECRET_KEY` | Django secret | dev-only value |
| `DEBUG` | `True` / `False` | `True` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated UI origins | `http://127.0.0.1:5173,http://localhost:5173` |
| `DJANGO_TIME_ZONE` | Day boundary for occupancy history | `Asia/Kolkata` |
| `EVAL_*_USERNAME` / `EVAL_*_PASSWORD` | Demo accounts created by `seed_demo` | usernames default to `demo_*`; no default passwords |

## Seeding
`python manage.py seed_demo` is idempotent: it creates or updates the 25 locations, one shuttle, the three demo accounts (from `EVAL_*`), six demo pallets, six days of occupancy history and today's snapshot. Re-running never duplicates records or deletes non-demo data. A demo account whose password variable is missing is skipped with a warning.

`evaluation.json` runs `seed_demo` during evaluator setup and uses `/health/` as the readiness path.

## Tests
```powershell
python manage.py test core
```
17 API tests covering auth, role permissions, load/unload validation and conflicts, dashboard history (including carry-forward), daily snapshots and user administration.

## Health check
`GET /health/` (and `/`) returns `{"status": "ok"}` without authentication.

## Hosted
Render free web service + Neon Postgres.
- Build: `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput && python manage.py seed_demo`
- Start: `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
- Free tier sleeps when idle (~50 s cold start).
- Local uses SQLite, where `select_for_update` is a no-op; the hosted Postgres applies real row locks. Database constraints protect both.