# Krikbuzz Live Architecture

## System Overview

One Docker image serves the compiled React + Vite + Tailwind SPA, REST API (`/api/*`), and native WebSocket hub (`/ws`) from a single origin.

```mermaid
flowchart LR
    Client["Mobile Web Client (React + PWA)"]
    API["FastAPI + uvicorn (1 or 2 workers)"]
    Hub["RealtimeHub (per-socket asyncio.Queue)"]
    Sim["Simulator Loop (SELECT ... FOR UPDATE)"]
    PG[("Supabase Postgres (Session pooler :5432)")]
    Redis[("Redis (optional G1: pub/sub, rate limit, lock)")]
    LLM["Gemini Flash-Lite -> Groq fallback"]

    Client -- "HTTPS /api/*" --> API
    Client -- "WSS /ws?matchId=demo&since=N" --> Hub
    API --> PG
    API --> LLM
    Sim --> PG
    Sim -- "publish after commit" --> Hub
    Hub <--> Redis
    API <--> Redis
```

## File Map

- `backend/app/main.py` — App lifespan, GZip, `X-Instance-Id`, optional Redis wiring, static SPA fallback, startup seeding.
- `backend/app/config.py` — Stdlib `.env` loader, frozen `Settings`, per-worker `instance_id`.
- `backend/app/db.py` — Shared `asyncpg` pool (`statement_cache_size=0`, `max_size=5` or `4` when `WEB_CONCURRENCY > 1`, TLS for cloud hosts).
- `backend/app/auth.py` — Signup/login, HS256 JWTs, manual Bearer parsing (`401` on missing header), `require_admin` (`403` for fans), `bcrypt` in `asyncio.to_thread`.
- `backend/app/cricket.py` — Pure T20 scoring rules, `next_over_target`, `score_prediction`.
- `backend/app/script.py` — Deterministic 229-ball match generated with `random.Random(42)`.
- `backend/app/simulator.py` — Transactional `bowl_next_ball()`, atomic prediction scoring, Lua-owned `LeaderLock`, resilient loop.
- `backend/app/hub.py` — Non-blocking fan-out hub with optional Redis `psubscribe`.
- `backend/app/matches.py` — `/api/matches`, `/api/matches/:id/balls`, admin `/simulate`, and `/ws` replay-then-live protocol.
- `backend/app/predictions.py` — Atomic prediction lock insert (`WHERE NOT EXISTS`), personal picks, leaderboard.
- `backend/app/ratelimit.py` — Sliding-window limiter (Redis sorted set via Lua, or in-memory deque).
- `backend/app/chat.py` — Local Latin-script abuse filter + AI moderation + realtime broadcast.
- `backend/app/llm.py` — Multi-provider OpenAI-compatible client (`gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `openai/gpt-oss-20b`), commentary batch seeder, number grounding verifier.
- `backend/app/ask.py` — Intent-only LLM classifier + keyword fallback + deterministic Python stat computation.
- `backend/app/summary.py` — End-of-innings stats + grounded 3-highlight generator cached at `script_idx = -1 / -2`.

## Data Model (`schema.sql`)

| Table | Primary Key & Indexes | Purpose |
| --- | --- | --- |
| `users` | `id BIGSERIAL PK`, `email UNIQUE` (lowercase) | Fan & admin accounts (`bcrypt` hash, `CHECK role IN ('fan','admin')`) |
| `matches` | `id TEXT PK` | Match metadata (`demo` row locked via `SELECT ... FOR UPDATE` per ball) |
| `balls` | `PK (match_id, seq)`, `INDEX (match_id, cycle, innings, over_no)` | Append-only deliveries with running score totals; fixed-width columns ordered before `TEXT` to cut padding |
| `commentary` | `PK (match_id, script_idx)` | One cached line per `script_idx` (and `-1` / `-2` for innings summaries), joined on read |
| `predictions` | `id BIGSERIAL PK`, `UNIQUE (match_id, cycle, innings, over_no, user_id)` | Over run-bucket picks (`points` stays `NULL` until scored) |
| `chat_messages` | `id BIGSERIAL PK`, `INDEX (match_id, id DESC)` | Persisted moderated fan chat messages |

## Life of One Ball

1. Every `BALL_INTERVAL` seconds (default `2.5s`), the simulator loop checks its optional Redis `LeaderLock` (`SET NX EX 10`, refreshed atomically via Lua compare-and-expire).
2. `bowl_next_ball()` opens a single Postgres transaction and locks the match row (`SELECT id FROM matches WHERE id = $1 FOR UPDATE`). This guarantees `seq` never collides even if an admin calls `POST /api/matches/demo/simulate` simultaneously or two workers briefly contend for the lock.
3. It reads the latest row in `balls`, computes `(seq + 1, cycle, script_idx)` from `DEMO_SCRIPT` (wrapping `script_idx` to `0` and incrementing `cycle` after the final delivery), and inserts the ball with running totals already calculated.
4. It reads the cached commentary line (if present) from `commentary` via `script_idx`.
5. If `over_ended` or `innings_ended` (including early all-out or chased target mid-over), it scores all `WHERE points IS NULL` predictions for that `(match_id, cycle, innings, over_no)` using the exact SQL sum of runs in that over.
6. The transaction **commits first**, and only then does `hub.publish()` serialize the JSON payload once and fan it out (locally or through Redis pub/sub).
7. If predictions were scored, a `leaderboard` frame (no `seq`) is published. If the innings ended, `publish_innings_summary()` runs in a background task so it never blocks the next ball.

## Reconnect Without Missed Balls or Duplicates

```mermaid
sequenceDiagram
    participant C as Client (lastSeq=100)
    participant H as RealtimeHub
    participant DB as Postgres

    C->>H: Connect /ws?matchId=demo&since=100
    H->>H: Accept & register asyncio.Queue FIRST
    Note over H: Live balls (e.g. 102, 103) buffer in queue
    H->>DB: Borrow conn, fetch seq > 100 (chunks of 500), release
    DB-->>H: Balls 101, 102
    H-->>C: Send 101, 102 (last_sent = 102)
    H->>H: Drain queue
    H-->>C: Drop 102 (seq <= last_sent), send 103
```

No DB connection is ever held for the lifetime of a socket; each replay chunk borrows and releases a connection immediately. If a client's queue fills (`maxsize=1000`), that slow client is closed with code `1013` so it reconnects with `since` instead of starving healthy fans. On the client, reconnect uses exponential backoff plus random jitter and drops duplicate `seq` values.

## Prediction Locking

- `nextOver` is derived from the latest ball's `over_no` and `innings_ended`: once the first delivery of an over (even a wide) is inserted, predictions lock for that over and advance to the next over (or next innings/cycle).
- Insertion runs as a single atomic SQL statement: `INSERT INTO predictions ... SELECT ... WHERE NOT EXISTS (SELECT 1 FROM balls WHERE match_id=$1 AND cycle=$2 AND innings=$3 AND over_no=$4)`.
- A `UNIQUE (match_id, cycle, innings, over_no, user_id)` constraint prevents double taps and concurrent duplicate submissions (`409`).

## AI Guardrails

- **No per-ball LLM calls:** The repeating 229-ball script is pre-generated in batches of 20 (~13 requests once ever) and stored in `commentary`, keeping free-tier API quotas untouched during weeks of unattended runtime.
- **Strict commentary grounding:** The model receives only the single delivery's own fields (no total score/over/history). A regex check rejects any generated line containing a number not present in that ball's own fields; rejected lines fall back to deterministic template text.
- **Grounded Q&A (`Ask the match`):** The LLM **only** classifies the question into `{intent, player, innings, over}`. Python queries this cycle's balls, computes every statistic, and formats the response template. Out-of-scope questions return `"I can only answer from this match's ball data."`
- **Resilient fallbacks:** Every LLM feature works if all API keys hit `429` or fail (template commentary, deterministic keyword classifier for Ask, local blocklist for chat moderation, template innings highlights).
- **Chat rate-limit protection:** Attempts are recorded in the sliding window *before* calling the LLM, and moderation uses a tight `2.5s` total budget so spam cannot exhaust LLM quota or dodge the `10s` rate-limit window.

## Storage & Free-Tier Trade-offs

- **Supabase 500 MB limit:** `balls` places fixed-size columns (`BIGINT`, `TIMESTAMPTZ`, `INTEGER`, `SMALLINT`, `BOOLEAN`) before `TEXT` to cut alignment padding, and never duplicates commentary text per row. ~40 days at `2.5s`/ball (~1.38M rows) stays inside 500 MB.
- **Render 5 GB outbound bandwidth:** `GZipMiddleware` compresses HTTP responses, the frontend bundle is ~53 kB gzipped, and WebSocket replay caps at the latest `5000` balls so a stale `since=0` cannot drain the monthly quota.
- **Render Free Key Value (25 MB, ephemeral):** Used only for pub/sub, sliding-window counters, and the short-TTL leader lock. Postgres remains the single source of truth.
- **Single-instance vs Redis:** Running with `REDIS_URL` unset keeps the default free deployment simple; setting `REDIS_URL` + `WEB_CONCURRENCY=2` scales out with zero code changes.

## What Breaks First at 100,000 Fans

1. **Fan-out bandwidth & event loop CPU on one small container:** ~400 bytes × 100,000 clients ≈ **40 MB per ball** (~16 MB/s at 2.5s intervals), exhausting Render Free's network, RAM (~100k sockets + queues), and 0.1 vCPU immediately.
2. **Reconnect storm on Postgres:** If a node restarts, 100k clients reconnecting with `since` simultaneously would overwhelm the 5-connection DB pool.
3. **LLM moderation bursts & in-memory rate limits:** Thousands of chat messages/second would saturate free LLM limits and bypass single-worker memory limits.

**Production fixes:**
- Horizontally scale many dedicated WebSocket gateway instances behind an L4/L7 load balancer, connected via Redis pub/sub (or NATS/Kafka).
- Serve recent-ball replays (last ~200–500 balls) from an **in-memory ring buffer / Redis stream** on each gateway so reconnects rarely touch Postgres.
- Enforce jittered exponential reconnect backoff and edge CDN caching for HTTP reads (`/api/matches`, `/api/matches/:id/leaderboard`).
- Upgrade Postgres (larger pool + read replicas) and move chat moderation to a dedicated low-latency classifier with queued async review for borderline text.
