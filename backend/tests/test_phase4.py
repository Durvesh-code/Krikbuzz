from __future__ import annotations

import asyncio

from app.chat import is_locally_abusive
from app.ratelimit import SlidingWindowLimiter


def test_sliding_window_rate_limiter_5_per_10s():
    async def run():
        limiter = SlidingWindowLimiter("test-chat", max_events=5, window_seconds=10.0)
        for i in range(5):
            assert await limiter.allow(user_id := "u1", now=100.0 + i * 0.5) is True
        # 6th message inside 10s window is rejected.
        assert await limiter.allow("u1", now=103.0) is False
        # Separate user is unaffected.
        assert await limiter.allow("u2", now=103.0) is True
        # Once the oldest event (100.0) falls past 10s, one slot opens.
        assert await limiter.allow("u1", now=110.1) is True
        assert await limiter.allow("u1", now=110.2) is False

    asyncio.run(run())


def test_local_abuse_blocklist_catches_slurs_without_false_positives():
    assert is_locally_abusive("great shot by Iyer!") is False
    assert is_locally_abusive("classic pass through covers") is False
    assert is_locally_abusive("what a match, because he bowled fast") is False
    assert is_locally_abusive("you are an idiot") is True
    assert is_locally_abusive("f@ck this") is False  # @->a gives fack, left to LLM
    assert is_locally_abusive("sh1t bowling") is True
    assert is_locally_abusive("chutiya shot") is True
    assert is_locally_abusive("zhavnya") is True
    assert is_locally_abusive("fuuuuuck") is True
    assert is_locally_abusive("f u c k") is True
    assert is_locally_abusive("b c") is True
