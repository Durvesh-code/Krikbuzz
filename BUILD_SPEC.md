# Krikbuzz Live: Build Spec

For the coding agent. Read the whole file before writing anything.

## 0. Rules for the agent
1. Build one phase at a time (section 12), then stop.
2. Before coding a phase, explain the plan in simple words and wait for "ok".
3. After a phase, explain every file you touched in plain English, then ask me 3 questions about it. I have to defend this code in an interview.
4. Keep code small and readable. No new library without saying why.
5. Never commit secrets. `.env` goes in `.gitignore`.
6. Commit at the end of each phase with a clear message.
7. Don't change the API contract. If something here is wrong or impossible, tell me first.

## 1. Goal and hard limits
- Real-time cricket match centre with AI. Demo match id `demo`, loops forever.
- Deadline 27 Dec 2026, 11:59 PM IST. Must stay up until 31 Jan 2027, unattended.
- One live URL serves the UI, `/api/*` and `/ws`.
- Graders test the live URL automatically, then interview me on the code.

## 2. Stack
- Backend: Python 3.12, FastAPI, uvicorn, asyncpg (plain SQL, no ORM), Pydantic v2, PyJWT, bcrypt, httpx, redis.asyncio.
- DB: Supabase Postgres, Singapore, **Session pooler** connection string.
- Frontend: React + Vite + Tailwind, built and served by FastAPI.
- Host: Render free web service (Docker, Singapore), pinged by UptimeRobot.
- LLM, in this order: Gemini `gemini-3.5-flash-lite`, Gemini `gemini-3.1-flash-lite`, Groq `openai/gpt-oss-20b`.
- Redis: optional, used only when `REDIS_URL` is set.

## 3. Repo layout
```
backend/app/
  main.py  config.py  db.py  auth.py  matches.py
  cricket.py      pure scoring rules, no DB
  script.py       seeded demo match
  simulator.py    ball loop
  hub.py          WebSocket hub + local/Redis bus
  predictions.py  chat.py  ask.py  llm.py
backend/tests/
frontend/src/
scripts/contract_test.py
schema.sql  Dockerfile  docker-compose.yml  .env.example
README.md  ARCHITECTURE.md
```

## 4. Env vars
`DATABASE_URL`, `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `REDIS_URL` (optional), `BALL_INTERVAL=2.5`, `WEB_CONCURRENCY=1`

## 5. API contract
Success returns 200. Bearer token is required on every POST except signup and login. GETs and `/ws` are public. Unknown match returns 404.

| Route | Behaviour |
|---|---|
| `GET /api/health` | exactly `{"status":"ok"}`, no DB call, instance id in `X-Instance-Id` header |
| `POST /api/auth/signup` `{email,password,name}` | `{token,user}`. Duplicate email 409. Ignore any `role` from the client |
| `POST /api/auth/login` | `{token,user}`. Wrong password 401 |
| `GET /api/matches` | `{matches:[{id,title,innings,runs,wickets,overs,runRate,lastSeq,nextOver:{innings,over}}]}` |
| `GET /api/matches/:id/balls?since=<seq>` | `{balls:[...]}`, seq > since, ascending, max 5000 |
| `WS /ws?matchId=<id>&since=<seq>` | missed balls, then live |
| `POST /api/matches/:id/predictions` `{innings,over,bucket}` | bucket `"0-5"`, `"6-10"`, `"11+"`. Not the next over 409, duplicate 409, bad bucket 422 |
| `GET /api/matches/:id/leaderboard` | `{leaderboard:[{userId,name,points}]}` |
| `POST /api/matches/:id/chat` `{text}` | rate limit 429, abuse 422 |
| `GET /api/matches/:id/chat` | last 50 messages, for the UI |
| `POST /api/matches/:id/ask` `{question}` | `{answer}` |
| `POST /api/matches/:id/simulate` | admin only (no token 401, fan 403). Bowls the next ball now |

Ball message:
```json
{"type":"ball","seq":1234,"matchId":"demo","cycle":3,"innings":1,"over":13,"ball":4,
 "batter":"R. Iyer","bowler":"S. Khan","runs":4,"extraType":null,"extraRuns":0,
 "isWicket":false,"commentary":"...",
 "score":{"runs":112,"wickets":3,"overs":"12.4","runRate":8.84}}
```
- `over` is 1-based. `ball` is the legal ball being bowled, 1 to 6 (a wide repeats the number). `runs` means off the bat.
- Other frames (`chat`, `leaderboard`, `summary`) must NOT have a `seq` field.

## 6. Database (`schema.sql`, run once in Supabase SQL editor)
```
users(id, email UNIQUE lowercase, name, password_hash, role DEFAULT 'fan', created_at)
matches(id TEXT PK, title, team_a, team_b)
balls(match_id, seq BIGINT, cycle, innings, over_no, ball_no, script_idx,
      batter, bowler, runs_bat, extra_type, extra_runs, is_wicket, wicket_type,
      total_runs, total_wickets, legal_balls, created_at,
      PRIMARY KEY (match_id, seq))
      INDEX (match_id, cycle, innings, over_no)
commentary(match_id, script_idx, text, PRIMARY KEY (match_id, script_idx))
predictions(id, match_id, cycle, innings, over_no, user_id, bucket, points NULL,
      created_at, UNIQUE (match_id, cycle, innings, over_no, user_id))
chat_messages(id, match_id, user_id, text, created_at)
```
- Never delete balls. Never reset `seq`. Each match loop adds 1 to `cycle`.
- Each ball row stores the score after that ball, so scoreboard = last row.
- Don't copy commentary into `balls`; join on `script_idx`. This keeps 12 to 14 lakh rows inside the 500 MB free limit. Check DB size weekly.

## 7. Cricket rules (`cricket.py`)
- T20: 2 innings of 20 overs, 11 a side, fictional teams and players.
- Wide / no-ball: +1 run plus any runs taken, not a legal ball.
- Bye / leg bye: legal ball, counted as extras, not batter runs.
- Balls faced: every delivery except wides. Bowler concedes bat runs, wides, no-balls.
- Over ends after 6 legal balls. Odd runs taken swap strike; over end swaps again.
- No wickets on wides or no-balls.
- Innings ends at 10 wickets, 20 overs, or target chased.
- `runRate = total_runs * 6 / legal_balls` (0 when no legal ball).

## 8. Simulator
- `script.py` builds every delivery of the match with `random.Random(42)`.
- Fixed schedule, one ball every 2.5 s. No pause between overs, innings or loops.
- `bowl_next_ball()`, in one transaction: lock the match row (`SELECT ... FOR UPDATE`), read the last ball, work out the next one from `script_idx`, insert it, score predictions if the over ended. Commit, then publish.
- Because it reads the last row each time, a restart continues where it stopped.
- `/simulate` calls the same function, so `seq` never clashes.
- Wrap every tick in try/except and log. One DB error must not kill the loop. Keep a reference to the task.

## 9. Realtime (`hub.py`)
Each socket gets one `asyncio.Queue(maxsize=1000)`.
1. Accept, then put the queue in the match's set FIRST, so live events pile up in it.
2. Read balls with `seq > since` from DB in chunks of 500, send in order, remember `last_sent`.
3. Drain the queue forever, skipping balls with `seq <= last_sent`.

This gives no gaps and no duplicates.
- Turn each event into JSON once, then `put_nowait` into every queue.
- Full queue means a slow client: close it. It reconnects with `since`.
- No `since`: live only.
- Run a receive task beside the sender to detect disconnects. Remove the queue in `finally`.
- **Never hold a DB connection for the life of a socket.** Borrow, query, release. Pool `max_size=5`.
- Bus: `publish(match_id, event)`. Without `REDIS_URL`, broadcast locally. With it, use Redis pub/sub and each instance sends to its own sockets.
- Client: keep `lastSeq`, reconnect with backoff plus random jitter, drop duplicates by `seq`.

## 10. Features
### Auth (M1)
bcrypt cost 10, run with `asyncio.to_thread` so hashing never delays balls. JWT signed with `JWT_SECRET`, with expiry. Check role on the server. Seed the admin from env at startup with `ON CONFLICT DO NOTHING`.

### Predictions (M4)
- Accept only the next over. An over starts with its first delivery, even a wide.
- Server works out `cycle` itself and handles the innings and loop boundaries.
- One SQL statement: insert only if no ball exists for that over. UNIQUE stops double taps.
- When the over ends: exact bucket 10, neighbouring bucket 3, else 0. Update only `WHERE points IS NULL`.
- Then publish a `leaderboard` frame. Points add up across loops.

### Chat (M5)
Auth, rate limit, length up to 300, local blocklist (English plus Hindi/Marathi abuse typed in Latin script), LLM check returning `{"abusive":true|false}`, save, publish. Abuse returns 422.
- Sliding window: 5 per 10 s per user (Redis sorted set if Redis is on, else memory).
- If every LLM fails, the local list still applies and clean messages go through.

### Commentary (M6a)
- At startup a background task generates lines for the whole script, 20 balls per request, 10 s between requests, and saves them. Skip lines already saved.
- Give the model only the ball's own fields.
- A ball goes out with its saved line, or a template ("S. Khan to R. Iyer, FOUR."). Never wait for the LLM.
- Reject a line with any number that isn't in that ball's data.

### Ask the match (M6b)
- The LLM only classifies the question into `{intent, player, innings, over}`.
- Intents: score, run_rate, target, extras, top_scorer, batter, best_bowler, bowler, boundaries, over_runs, last_wicket, current_players, summary, unsupported.
- Code computes the answer from this cycle's balls and fills a sentence template. The LLM never writes a number.
- unsupported: "I can only answer from this match's ball data."
- LLM down: keyword matching for the same intents. Limit 10 per minute per user.

### Innings summary (G2)
At innings end, code computes stats and the LLM writes 3 highlights from only those. The script repeats, so save once in `commentary` (`script_idx` -1 and -2) and reuse. Publish a `summary` frame. Template fallback.

### LLM (`llm.py`)
One async function over both providers' OpenAI-compatible endpoints. 4 s timeout; on error or 429 try the next; return None if all fail. For gpt-oss set `reasoning_effort` to `low`. Free limits are small (Gemini Flash-Lite about 500/day, Groq 100/day), so never call the LLM once per live ball.

### UI (M7)
- Mobile first. Sticky scoreboard. Tabs: Live, Predict, Table, Chat, Ask.
- Anyone can watch. Login needed to predict, chat, ask.
- Loading, empty, error and "reconnecting" states. Feed keeps the last 100 items.
- Real buttons and labels, visible focus, an `aria-live="polite"` line that announces only wickets, boundaries and end of over.
- First load: `GET /api/matches`, then connect with `since = lastSeq - 30`.

### Bonus (only after everything above works live)
1. Voice Ask: browser SpeechRecognition and speechSynthesis. Hide the mic if unsupported.
2. PWA offline scorecard: vite-plugin-pwa, last score in localStorage.

Skip push notifications.

## 11. Deploy
- Dockerfile in 2 stages: Node builds the frontend; `python:3.12-slim` runs `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers ${WEB_CONCURRENCY:-1}`.
- Register API and `/ws` routes first, then static files with `index.html` fallback.
- Render: Web Service, Docker, Singapore, Free, set env vars, health check path `/api/health`. Keep no other free service in the workspace (750 hours a month).
- UptimeRobot: HTTP check on `/api/health` every 5 minutes.
- G1 (last): Render free Key Value in Singapore, set `REDIS_URL` and `WEB_CONCURRENCY=2`. Only the worker holding a Redis lock (`SET NX EX 10`, refreshed each tick) runs the simulator and background jobs.
- `docker-compose.yml`: postgres, redis, api1 (port 8001), api2 (port 8002), to show both receiving the same balls.

## 12. Phases
1. Tue 22: skeleton. `/api/health`, echo `/ws`, React hello page, Dockerfile, live on Render, DB connected.
2. Wed 23: schema, auth and roles, `cricket.py` with tests, script.
3. Thu 24: simulator, balls API, hub with replay, live screen.
4. Fri 25: predictions, leaderboard, chat, moderation.
5. Sat 26: commentary, Ask, UI polish, bonus.
6. Sun 27: G2, then G1 only if all else passes. Contract test on the live URL, docs, submit by 6 PM.

## 13. Tests
- pytest: cricket rules, prediction scoring, rate limiter.
- `scripts/contract_test.py BASE_URL` checks: health; signup and login; fan gets 403 on simulate even after signing up with `role:"admin"`; 50 WebSocket clients get each seq within 1 s of each other; reconnect has no gaps or duplicates; prediction lock and duplicate; 6th chat message 429; abusive text 422; Ask gives a grounded answer.

## 14. Docs, written at the end from the real code
- `README.md`: what it is, live link, run locally, env vars, API, assumptions (overs are 1-based; "3 for the next one" means a neighbouring bucket; GETs are public), what I'd do next.
- `ARCHITECTURE.md`: Mermaid diagram, life of one ball, reconnect, prediction lock, AI guardrails, trade-offs, what breaks at 100k fans.

## 15. Interview answers to understand
- **Missed balls:** queue is registered first, then DB replay of `seq > since`, then drain the queue and skip repeats.
- **Invented stats:** the model only picks the question type; code produces every number; commentary sees one ball and is checked; anything else is refused.
- **100,000 fans:** fan-out from one small server breaks first. About 400 bytes x 100k is 40 MB per ball, roughly 16 MB/s. Next, a reconnect storm on Postgres. Fix: many WebSocket instances with Redis pub/sub behind a load balancer, recent balls cached in memory, jittered reconnect, a paid DB.
