# Krikbuzz Live

A mobile-first, real-time cricket match centre with AI commentary, grounded match Q&A, over-by-over predictions, live leaderboard, and moderated fan chat.

- **Live URL:** https://krikbuzz-3ox3.onrender.com
- **Demo match ID:** `demo` (`Mumbai Mavericks vs Bengaluru Blazers`, looping continuously every ~2.5s per delivery)

## Features

- **Auth & Roles (M1):** Email/password signup and login with `bcrypt` (cost 10 in worker thread) and HS256 JWTs. Client-supplied `role` on signup is ignored; admin routes enforce role server-side (`401` anonymous, `403` fan).
- **Live Feed & Scoring Engine (M2):** Pure T20 rules engine (`backend/app/cricket.py`) handling wides, no-balls, byes, leg byes, strike swaps, over-end swaps, wicket bans on wides/no-balls, `overs` (legal balls only), and `runRate`, plus a live **This Over** pill strip and Innings 2 chase equation (`Target · Need X off Y · RRR`).
- **Full Scorecard:** Carbon Broadcast Dark **Scorecard** tab (`GET /api/matches/:id/scorecard`) showing batters (`R`, `B`, `4s`, `6s`, `SR`, dismissal/`not out *`), `Did not bat`, `Extras`, `TOTAL`, `Fall of Wickets` pills, and bowlers (`O`, `M`, `R`, `W`, `Econ`) with live team switching.
- **Realtime Hub & Replay (M3):** Native WebSocket at `/ws?matchId=<id>&since=<seq>` with gapless, duplicate-free catch-up replay and jittered exponential backoff reconnect.
- **Predictions & Leaderboard (M4):** Predict the next over's runs bucket (`0-5`, `6-10`, `11+`). Locked atomically on the first delivery (including wides), one pick per user per over, scored after the over (`10` exact, `3` adjacent, `0` otherwise), live leaderboard broadcast over WebSocket.
- **Fan Chat & Moderation (M5):** Real-time per-match chat, sliding-window rate limit (`5` messages / `10s`), local English/Hindi/Marathi Latin-script blocklist, and AI moderation (`422`).
- **Grounded AI (M6):**
  - Pre-generated one-line ball commentary (`20` balls/request, cached once in `commentary`), validated so no ungrounded numbers are allowed, template fallback if unavailable.
  - **Ask the Match** lets the LLM classify intent only; Python computes every number from the current cycle's stored deliveries, with keyword fallback and explicit refusal for out-of-scope questions.
- **Innings Highlights (G2):** Generates 3 grounded highlights when an innings ends (cached at `script_idx = -1 / -2`), broadcasts a `summary` WebSocket frame.
- **Redis Scaling (G1):** Optional `REDIS_URL` enables Redis pub/sub fan-out, Redis sliding-window rate limits, and a Lua-guarded distributed simulator leader lock.
- **Bonus:** Voice Ask (Web Speech API, hidden if unsupported) and offline scorecard PWA (`manifest.webmanifest`, `sw.js`, last score cached in `localStorage`).

## Run Locally

### Option 1: Docker Compose (2 API instances + Postgres + Redis)

```bash
docker compose up --build
```

- API 1: `http://localhost:8001`
- API 2: `http://localhost:8002`

Both share the same Postgres and Redis instances; only the leader runs the ball simulator, and both push every ball to their connected WebSocket clients.

### Option 2: Direct Dev

1. Apply `schema.sql` to a PostgreSQL database.
2. Copy `.env.example` to `.env` and fill in `DATABASE_URL`, `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` (and optional `GEMINI_API_KEY`, `GROQ_API_KEY`, `REDIS_URL`).
3. Build the frontend:
   ```bash
   cd frontend && npm ci && npm run build && cd ..
   ```
4. Install backend dependencies and run FastAPI:
   ```bash
   python -m venv backend/.venv
   backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt
   cd backend && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

*(On Windows, use `backend\.venv\Scripts\pip` and `backend\.venv\Scripts\uvicorn`.)*

## Environment Variables

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | Yes | — | Postgres DSN (use Supabase Session pooler port `5432`) |
| `JWT_SECRET` | Yes | — | HS256 signing key for Bearer JWTs |
| `ADMIN_EMAIL` | Yes | — | Seeded admin account email |
| `ADMIN_PASSWORD` | Yes | — | Seeded admin account password |
| `GEMINI_API_KEY` | Optional | — | Gemini Flash-Lite (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`) |
| `GROQ_API_KEY` | Optional | — | Groq fallback (`openai/gpt-oss-20b`, `reasoning_effort: low`) |
| `OPENROUTER_API_KEY` | Optional | — | OpenRouter fallback (called only if Gemini and Groq fail) |
| `OPENROUTER_MODEL` | Optional | `openrouter/free` | OpenRouter model id (`openrouter/free` or a specific `:free` model) |
| `REDIS_URL` | Optional | — | Enables G1 pub/sub, distributed rate limit, and leader lock |
| `BALL_INTERVAL` | Optional | `2.5` | Seconds between simulated deliveries |
| `WEB_CONCURRENCY` | Optional | `1` | `uvicorn` worker count (`2` with Redis for G1) |

## API Contract

| Route | Auth | Behaviour |
| --- | --- | --- |
| `GET /api/health` | Public | Exact `{"status":"ok"}`, no DB call, `X-Instance-Id` header |
| `POST /api/auth/signup` | Public | `{email,password,name}` → `{token,user}` (`409` dup, ignores `role`) |
| `POST /api/auth/login` | Public | `{email,password}` → `{token,user}` (`401` wrong creds) |
| `GET /api/matches` | Public | Current match summaries including `lastSeq` and `nextOver` |
| `GET /api/matches/:id/scorecard` | Public | Full batting, bowling, extras, FOW, and did-not-bat scorecard |
| `GET /api/matches/:id/balls?since=<seq>` | Public | Up to `5000` balls with `seq > since`, ascending |
| `WS /ws?matchId=<id>&since=<seq>` | Public | Replays missed balls (capped at latest `5000`), then live frames |
| `POST /api/matches/:id/predictions` | Bearer | `{innings,over,bucket}` (`409` locked/dup, `422` bad bucket) |
| `GET /api/matches/:id/predictions/mine` | Bearer | Caller's last 20 predictions |
| `GET /api/matches/:id/leaderboard` | Public | Top 50 fan standings |
| `GET /api/matches/:id/chat` | Public | Last 50 chat messages |
| `POST /api/matches/:id/chat` | Bearer | `{text}` (`429` rate limit, `422` moderation) |
| `POST /api/matches/:id/ask` | Bearer | `{question}` → `{answer}` (`429` at 10/min/user) |
| `POST /api/matches/:id/simulate` | Admin | Bowls next ball immediately (`401` anon, `403` fan) |

Non-ball WebSocket frames (`chat`, `leaderboard`, `summary`) never contain a `seq` field.

## Testing

```bash
# Unit tests
PYTHONPATH=backend backend/.venv/bin/pytest -v backend/tests

# Live end-to-end contract test (includes 50 WS clients + reconnect replay)
ADMIN_EMAIL=... ADMIN_PASSWORD=... python scripts/contract_test.py https://your-app.onrender.com
```

## Key Assumptions

- `over` in ball frames and predictions is **1-based** (`1..20`); `ball` is the legal ball being bowled (`1..6`, repeated on wides/no-balls). Display notation shows `{over - 1}.{ball}` to match `score.overs`.
- "3 for the next one" in prediction scoring means the adjacent bucket (`0-5` ↔ `6-10` ↔ `11+`).
- All `GET` routes and `/ws` are public so any fan can watch without logging in; all mutating `POST` routes (except signup/login) require Bearer auth.
- `balls` are never deleted and `seq` never resets; each replay loop increments `cycle`. Compact `SMALLINT` column ordering and a separate `commentary` table keep ~40 days of continuous play inside Supabase Free's 500 MB limit.
- WebSocket replay caps at the latest `5000` balls if a client requests a very old `since` (such as `since=0` after weeks of uptime) to protect Render's 5 GB/month free outbound bandwidth.

## Test Logins

- **Fan account:** Sign up directly on the live UI (`POST /api/auth/signup`) with any email and password (client-sent `role` is ignored; every signup is created as `fan`).
- **Admin account:** Seeded automatically at startup from `ADMIN_EMAIL` / `ADMIN_PASSWORD` environment variables (never committed to Git). Local Docker Compose uses `admin@krikbuzz.local` / `admin-dev-password` (`docker-compose.yml`).

## Feature Status

| Requirement | Status | Notes |
| --- | --- | --- |
| M1 Auth & roles | Done | HS256 JWT + `bcrypt` cost 10 in worker thread; server-side `fan`/`admin` checks |
| M2 Live feed & scorecard | Done | Pure T20 scoring rules + full Carbon Broadcast Dark Scorecard + over-by-over `< >` |
| M3 Realtime & replay | Done | 50 WS clients verified live on Render (`0.031s` spread) + gapless/dup-free replay |
| M4 Predictions & leaderboard | Done | Atomic `WHERE NOT EXISTS` lock, `UNIQUE` duplicate guard, live WS leaderboard |
| M5 Fan chat & moderation | Done | Realtime chat, `5/10s` sliding-window limit (`429`), blocklist + AI moderation (`422`) |
| M6a AI ball commentary | Done | Pre-generated in batches of 20 (~13 requests once ever), number-grounded + fallback |
| M6b Ask the match | Done | Intent-only LLM + deterministic Python computation + keyword fallback + refusal |
| M7 Product quality | Done | Carbon Broadcast Dark responsive UI (`390×844` / `1440×900`), a11y basics, states |
| G1 Redis pub/sub scaling | Done | Verified in Docker Compose (`api1` + `api2`, `0.000s` diff); toggle via `REDIS_URL` |
| G2 AI innings summary | Done | 3 grounded highlights cached at `script_idx = -1 / -2`, template fallback |
| Bonus: PWA offline scorecard | Done | `manifest.webmanifest`, `sw.js`, `localStorage` last score, offline banner |
| Bonus: Voice Ask | Done | Web Speech API mic + optional voice reply (hidden when unsupported) |
| Bonus: Push notifications | Skipped | Intentionally omitted to keep deployment simple and zero-cost |

## AI Usage Log

- **Development tooling:** Built iteratively with AI coding assistance (Antigravity / Gemini) following `BUILD_SPEC.md`, reviewed phase by phase, and tested with `pytest`, Docker Compose (`postgres` + `redis` + 2 API workers), and live `scripts/contract_test.py` runs against Render.
- **Runtime AI providers:** `Gemini` (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`), `Groq` (`openai/gpt-oss-20b`), and `OpenRouter` (`OPENROUTER_MODEL`, default `openrouter/free`). Interactive calls (chat moderation, Ask) prioritize fast Groq first; bulk background commentary prioritizes Gemini first.

## What I'd Do Next

- Add dedicated WebSocket fan-out gateways behind a load balancer with a hot in-memory ring buffer of the latest 200 balls to absorb reconnect storms.
- Add full batter/bowler scorecard modal and fall-of-wickets timeline derived from stored `balls`.
- Add Alembic migrations and automated GitHub Actions CI running `pytest`, frontend build, and contract tests against a Postgres service container.
- Add Web Push notifications for wickets once a paid always-on host is configured.
