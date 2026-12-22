"""End-to-end contract verifier for Krikbuzz Live.

Usage:
    python scripts/contract_test.py https://your-app.onrender.com

Optional env vars for admin simulate check:
    ADMIN_EMAIL=... ADMIN_PASSWORD=...
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid

import httpx
import websockets


def to_ws_url(base_url: str, path_and_query: str) -> str:
    if base_url.startswith("https://"):
        return "wss://" + base_url[len("https://") :] + path_and_query
    if base_url.startswith("http://"):
        return "ws://" + base_url[len("http://") :] + path_and_query
    raise ValueError(f"Unsupported BASE_URL: {base_url}")


async def test_50_clients_fanout(base_url: str, start_seq: int) -> int:
    # Open all 50 sockets first, then pick a strictly future ball so we measure
    # fan-out latency instead of TLS handshake skew.
    ws_url = to_ws_url(base_url, "/ws?matchId=demo")
    arrival_times: dict[int, float] = {}
    ready = asyncio.Event()
    opened = 0
    target_seq: dict[str, int | None] = {"seq": None}

    async def client_task(idx: int) -> None:
        nonlocal opened
        async with websockets.connect(ws_url, open_timeout=25) as ws:
            opened += 1
            if opened == 50:
                async with httpx.AsyncClient(base_url=base_url, timeout=15) as hc:
                    latest = next(
                        m["lastSeq"]
                        for m in (await hc.get("/api/matches")).json()["matches"]
                        if m["id"] == "demo"
                    )
                target_seq["seq"] = latest + 1
                ready.set()
            await ready.wait()
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
                if msg.get("type") != "ball":
                    continue
                if msg["seq"] == target_seq["seq"]:
                    arrival_times[idx] = time.monotonic()
                    return
                if msg["seq"] > (target_seq["seq"] or 0):
                    arrival_times[idx] = time.monotonic()
                    return

    tasks = [asyncio.create_task(client_task(i)) for i in range(50)]
    await asyncio.wait_for(ready.wait(), timeout=30)
    await asyncio.gather(*tasks)

    assert len(arrival_times) == 50, f"Only {len(arrival_times)}/50 clients received seq"
    spread = max(arrival_times.values()) - min(arrival_times.values())
    print(f"[PASS] 50 WS clients received seq={target_seq['seq']} within {spread:.3f}s spread")
    assert spread <= 1.0, f"Fan-out spread {spread:.3f}s exceeded 1.0s!"
    return int(target_seq["seq"])


async def test_reconnect_replay(base_url: str, last_seq: int) -> None:
    await asyncio.sleep(5.5)
    ws_url = to_ws_url(base_url, f"/ws?matchId=demo&since={last_seq}")
    received: list[int] = []
    async with websockets.connect(ws_url, open_timeout=15) as ws:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and len(received) < 3:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
            if msg.get("type") == "ball":
                received.append(msg["seq"])

    assert len(received) >= 2, f"Expected missed balls on replay, got {received}"
    expected = list(range(last_seq + 1, last_seq + 1 + len(received)))
    assert received == expected, f"Replay gap/dup! expected={expected} got={received}"
    print(f"[PASS] Reconnect replay gapless & dup-free: {received}")


async def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/contract_test.py BASE_URL")
        sys.exit(2)

    base_url = sys.argv[1].rstrip("/")
    suffix = uuid.uuid4().hex[:8]
    fan_email = f"contract-{suffix}@example.com"
    fan_pass = "TestPass123!"

    async with httpx.AsyncClient(base_url=base_url, timeout=15) as client:
        # 1. Health
        r = await client.get("/api/health")
        assert r.status_code == 200 and r.json() == {"status": "ok"}, r.text
        print("[PASS] GET /api/health == {'status': 'ok'} (instance=" + r.headers.get("X-Instance-Id", "?") + ")")

        # 2. Signup (attempting role escalation to admin must be ignored!)
        r = await client.post(
            "/api/auth/signup",
            json={"email": fan_email, "password": fan_pass, "name": "Contract Fan", "role": "admin"},
        )
        assert r.status_code == 200, r.text
        signup_data = r.json()
        assert signup_data["user"]["role"] == "fan", signup_data
        fan_token = signup_data["token"]
        fan_headers = {"Authorization": f"Bearer {fan_token}"}
        print("[PASS] Signup ignored client role='admin'")

        # Duplicate signup -> 409
        r = await client.post(
            "/api/auth/signup",
            json={"email": fan_email, "password": fan_pass, "name": "Dup Fan"},
        )
        assert r.status_code == 409, f"Expected 409, got {r.status_code}"

        # Wrong password -> 401
        r = await client.post(
            "/api/auth/login",
            json={"email": fan_email, "password": "wrong-password"},
        )
        assert r.status_code == 401, f"Expected 401, got {r.status_code}"

        # Valid login -> 200
        r = await client.post(
            "/api/auth/login",
            json={"email": fan_email, "password": fan_pass},
        )
        assert r.status_code == 200 and r.json()["token"], r.text
        print("[PASS] Auth login, duplicate 409, and wrong-password 401")

        # 3. Simulate RBAC
        r = await client.post("/api/matches/demo/simulate")
        assert r.status_code == 401, f"Expected 401 without token, got {r.status_code}"
        r = await client.post("/api/matches/demo/simulate", headers=fan_headers)
        assert r.status_code == 403, f"Expected 403 for fan, got {r.status_code}"
        print("[PASS] /simulate enforces 401 (anon) and 403 (fan)")

        admin_email = os.environ.get("ADMIN_EMAIL", "").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_email and admin_password:
            ar = await client.post(
                "/api/auth/login",
                json={"email": admin_email, "password": admin_password},
            )
            assert ar.status_code == 200, ar.text
            admin_headers = {"Authorization": f"Bearer {ar.json()['token']}"}
            sr = await client.post("/api/matches/demo/simulate", headers=admin_headers)
            assert sr.status_code == 200 and sr.json()["type"] == "ball", sr.text
            print(f"[PASS] Admin /simulate bowled seq={sr.json()['seq']}")
        else:
            print("[SKIP] Admin /simulate (set ADMIN_EMAIL and ADMIN_PASSWORD to test)")

        # 4. Matches & balls API
        r = await client.get("/api/matches/unknown-match/balls")
        assert r.status_code == 404, f"Expected 404 for unknown match, got {r.status_code}"

        r = await client.get("/api/matches")
        assert r.status_code == 200, r.text
        demo = next(m for m in r.json()["matches"] if m["id"] == "demo")
        last_seq = demo["lastSeq"]
        next_over = demo["nextOver"]
        print(f"[PASS] GET /api/matches lastSeq={last_seq} nextOver={next_over}")

        rb = await client.get(f"/api/matches/demo/balls?since={max(0, last_seq - 5)}")
        assert rb.status_code == 200 and "balls" in rb.json(), rb.text
        seqs = [b["seq"] for b in rb.json()["balls"]]
        assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
        print(f"[PASS] GET /api/matches/demo/balls returned {len(seqs)} ordered balls")

        # 5. Predictions: bad bucket 422, valid 200, duplicate 409, wrong over 409
        r_bad = await client.post(
            "/api/matches/demo/predictions",
            headers=fan_headers,
            json={"innings": next_over["innings"], "over": next_over["over"], "bucket": "99+"},
        )
        assert r_bad.status_code == 422, f"Expected 422 for bad bucket, got {r_bad.status_code}"

        wrong_over = 1 if next_over["over"] != 1 else 2
        r_wrong = await client.post(
            "/api/matches/demo/predictions",
            headers=fan_headers,
            json={"innings": next_over["innings"], "over": wrong_over, "bucket": "6-10"},
        )
        assert r_wrong.status_code == 409, f"Expected 409 for wrong over, got {r_wrong.status_code}"

        # Re-read right before valid prediction in case the over rolled over.
        demo_now = next(m for m in (await client.get("/api/matches")).json()["matches"] if m["id"] == "demo")
        target = demo_now["nextOver"]
        r_ok = await client.post(
            "/api/matches/demo/predictions",
            headers=fan_headers,
            json={"innings": target["innings"], "over": target["over"], "bucket": "6-10"},
        )
        assert r_ok.status_code == 200, f"Expected 200 for valid prediction, got {r_ok.status_code} {r_ok.text}"
        r_dup = await client.post(
            "/api/matches/demo/predictions",
            headers=fan_headers,
            json={"innings": target["innings"], "over": target["over"], "bucket": "0-5"},
        )
        assert r_dup.status_code == 409, f"Expected 409 for duplicate prediction, got {r_dup.status_code}"
        lb = await client.get("/api/matches/demo/leaderboard")
        assert lb.status_code == 200 and "leaderboard" in lb.json()
        print("[PASS] Predictions bad-bucket 422, wrong-over 409, valid 200, dup 409, leaderboard 200")

        # 6. Chat: abuse 422, rate limit 429 on 6th message within 10s
        r_abuse = await client.post(
            "/api/matches/demo/chat",
            headers=fan_headers,
            json={"text": "you are an idiot"},
        )
        assert r_abuse.status_code == 422, f"Expected 422 for abuse, got {r_abuse.status_code}"

        # Use a fresh user for deterministic 6-message burst check.
        burst_r = await client.post(
            "/api/auth/signup",
            json={"email": f"burst-{suffix}@example.com", "password": fan_pass, "name": "Burst Fan"},
        )
        burst_headers = {"Authorization": f"Bearer {burst_r.json()['token']}"}
        statuses = []
        for i in range(6):
            cr = await client.post(
                "/api/matches/demo/chat",
                headers=burst_headers,
                json={"text": f"Great cricket shot {i}!"},
            )
            statuses.append(cr.status_code)
        assert statuses[:5] == [200, 200, 200, 200, 200] and statuses[5] == 429, statuses
        print("[PASS] Chat abuse 422 and 6th message rate-limited 429")

        # 7. Ask the match
        r_ask = await client.post(
            "/api/matches/demo/ask",
            headers=fan_headers,
            json={"question": "Who is the top scorer?"},
        )
        assert r_ask.status_code == 200 and r_ask.json().get("answer"), r_ask.text
        print(f"[PASS] Ask grounded answer: {r_ask.json()['answer']}")

        r_unsup = await client.post(
            "/api/matches/demo/ask",
            headers=fan_headers,
            json={"question": "What is the weather tomorrow?"},
        )
        assert r_unsup.status_code == 200 and "only answer from" in r_unsup.json()["answer"].lower(), r_unsup.text
        print(f"[PASS] Ask refusal: {r_unsup.json()['answer']}")

    # 8. WebSocket 50-client fanout + reconnect replay
    seen_seq = await test_50_clients_fanout(base_url, last_seq)
    await test_reconnect_replay(base_url, seen_seq)
    print("\nALL CONTRACT TESTS PASSED.")


if __name__ == "__main__":
    asyncio.run(main())
