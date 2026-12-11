from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

import pytest

from backend.llm.gemini_quota import GeminiLimits, GeminiQuota, GeminiQuotaUnavailable

MODEL = "gemini-example"


class Clock:
    def __init__(self, at: str = "2026-12-12T18:00:00+00:00") -> None:
        self.now = datetime.fromisoformat(at).timestamp()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_sliding_request_and_prompt_token_limits_reconcile_reported_usage():
    clock = Clock()
    quota = GeminiQuota({MODEL: GeminiLimits(rpm=2, tpm=10, rpd=20)}, clock=clock)
    reservation = quota.reserve(MODEL, 9)
    with pytest.raises(GeminiQuotaUnavailable):
        quota.reserve(MODEL, 2)
    quota.record_usage(reservation, input_tokens=4, total_tokens=60)
    clock.advance(10)
    quota.reserve(MODEL, 6)

    [usage] = quota.snapshot()["models"]
    assert usage["used"] == {"rpm": 2, "tpm": 10, "rpd": 2}
    assert usage["remaining"] == {"rpm": 0, "tpm": 0, "rpd": 18}
    assert usage["observed_total_tokens_last_minute"] == 60
    clock.advance(49.99)
    with pytest.raises(GeminiQuotaUnavailable):
        quota.reserve(MODEL, 1)
    clock.advance(0.01)
    quota.reserve(MODEL, 4)
    assert quota.snapshot()["models"][0]["used"] == {"rpm": 2, "tpm": 10, "rpd": 3}


@pytest.mark.parametrize(
    ("before_midnight", "reset"),
    [
        ("2026-12-12T07:59:59+00:00", "2026-12-12T08:00:00+00:00"),
        ("2026-07-12T06:59:59+00:00", "2026-07-12T07:00:00+00:00"),
    ],
)
def test_new_instance_keeps_daily_requests_until_pacific_midnight(before_midnight, reset):
    clock = Clock(before_midnight)
    limits = {MODEL: GeminiLimits(rpm=3, tpm=100, rpd=1)}
    GeminiQuota(limits, clock=clock).reserve(MODEL, 3)

    restarted = GeminiQuota(limits, clock=clock)
    assert restarted.snapshot()["daily_reset_at"] == reset
    with pytest.raises(GeminiQuotaUnavailable):
        restarted.reserve(MODEL, 3)

    clock.advance(1)
    restarted.reserve(MODEL, 3)
    # The request from yesterday still occupies the sliding minute.
    assert restarted.snapshot()["models"][0]["used"] == {"rpm": 2, "tpm": 6, "rpd": 1}


def test_simultaneous_requests_cannot_overbook_the_last_slot():
    limits = {MODEL: GeminiLimits(rpm=1, tpm=5, rpd=10)}
    clock = Clock()
    ready = Barrier(4, timeout=5)

    def reserve(_):
        ready.wait()
        try:
            GeminiQuota(limits, clock=clock).reserve(MODEL, 5)
        except GeminiQuotaUnavailable:
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(reserve, range(4))) == 1


def test_google_retry_headers_and_daily_quota_apply_only_to_the_rejected_model():
    clock = Clock("2026-12-12T07:55:00+00:00")
    caps = GeminiLimits(rpm=4, tpm=100, rpd=15)
    limits = {MODEL: caps, "other": caps}
    quota = GeminiQuota(limits, clock=clock)
    quota.apply_rate_limit(
        MODEL,
        {
            "details": [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "61.5s"},
            ]
        },
        "Sat, 12 Dec 2026 07:56:10 GMT",
    )
    quota.reserve("other", 1)
    restarted = GeminiQuota(limits, clock=clock)

    clock.advance(69.99)
    with pytest.raises(GeminiQuotaUnavailable):
        restarted.reserve(MODEL, 1)
    clock.advance(0.01)
    restarted.reserve(MODEL, 1)

    restarted.apply_rate_limit(
        MODEL,
        {
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "2s"},
            ]
        },
    )
    clock.advance(229)
    assert restarted.snapshot()["models"][0]["remaining"]["rpd"] == 0
    with pytest.raises(GeminiQuotaUnavailable):
        restarted.reserve(MODEL, 1)

    clock.advance(1)
    restarted.reserve(MODEL, 1)
    assert restarted.snapshot()["models"][0]["remaining"]["rpd"] == 14


def test_daily_error_without_retry_delay_resets_at_midnight():
    clock = Clock("2026-12-12T07:59:59+00:00")
    quota = GeminiQuota({MODEL: GeminiLimits(rpm=2, tpm=10, rpd=1)}, clock=clock)
    quota.apply_rate_limit(MODEL, {"message": "Daily project quota exceeded"})
    with pytest.raises(GeminiQuotaUnavailable):
        quota.reserve(MODEL, 1)

    clock.advance(1)
    quota.reserve(MODEL, 1)
