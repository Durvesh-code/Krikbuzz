-- Krikbuzz Live database schema (PostgreSQL / Supabase)
-- Run once in Supabase SQL Editor. Idempotent (safe to re-run).

CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'fan' CHECK (role IN ('fan', 'admin')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS matches (
    id     TEXT PRIMARY KEY,
    title  TEXT NOT NULL,
    team_a TEXT NOT NULL,
    team_b TEXT NOT NULL
);

-- Column order places 8-byte, 4-byte, 2-byte, 1-byte, then variable-length TEXT
-- fields to minimize PostgreSQL alignment padding across ~1.3M+ rows.
CREATE TABLE IF NOT EXISTS balls (
    seq           BIGINT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    cycle         INTEGER NOT NULL,
    innings       SMALLINT NOT NULL CHECK (innings IN (1, 2)),
    over_no       SMALLINT NOT NULL CHECK (over_no BETWEEN 1 AND 20),
    ball_no       SMALLINT NOT NULL CHECK (ball_no BETWEEN 1 AND 6),
    script_idx    SMALLINT NOT NULL,
    runs_bat      SMALLINT NOT NULL,
    extra_runs    SMALLINT NOT NULL DEFAULT 0,
    total_runs    SMALLINT NOT NULL,
    total_wickets SMALLINT NOT NULL,
    legal_balls   SMALLINT NOT NULL,
    is_wicket     BOOLEAN NOT NULL DEFAULT FALSE,
    match_id      TEXT NOT NULL REFERENCES matches(id),
    batter        TEXT NOT NULL,
    bowler        TEXT NOT NULL,
    extra_type    TEXT CHECK (extra_type IN ('wide', 'no_ball', 'bye', 'leg_bye')),
    wicket_type   TEXT CHECK (wicket_type IN ('bowled', 'caught', 'lbw', 'run_out', 'stumped')),
    PRIMARY KEY (match_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_balls_match_cycle_innings_over
    ON balls (match_id, cycle, innings, over_no);

-- Commentary is stored once per script_idx (and -1 / -2 for innings 1 / 2 summaries)
-- instead of duplicating text on every looped ball row.
CREATE TABLE IF NOT EXISTS commentary (
    match_id   TEXT NOT NULL REFERENCES matches(id),
    script_idx SMALLINT NOT NULL,
    text       TEXT NOT NULL,
    PRIMARY KEY (match_id, script_idx)
);

CREATE TABLE IF NOT EXISTS predictions (
    id         BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    cycle      INTEGER NOT NULL,
    user_id    BIGINT NOT NULL REFERENCES users(id),
    innings    SMALLINT NOT NULL CHECK (innings IN (1, 2)),
    over_no    SMALLINT NOT NULL CHECK (over_no BETWEEN 1 AND 20),
    points     SMALLINT,
    match_id   TEXT NOT NULL REFERENCES matches(id),
    bucket     TEXT NOT NULL CHECK (bucket IN ('0-5', '6-10', '11+')),
    UNIQUE (match_id, cycle, innings, over_no, user_id)
);

CREATE INDEX IF NOT EXISTS idx_predictions_match_user
    ON predictions (match_id, user_id);

CREATE TABLE IF NOT EXISTS chat_messages (
    id         BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id    BIGINT NOT NULL REFERENCES users(id),
    match_id   TEXT NOT NULL REFERENCES matches(id),
    text       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_match_id_desc
    ON chat_messages (match_id, id DESC);

INSERT INTO matches (id, title, team_a, team_b)
VALUES ('demo', 'Mumbai Mavericks vs Bengaluru Blazers', 'Mumbai Mavericks', 'Bengaluru Blazers')
ON CONFLICT (id) DO NOTHING;
