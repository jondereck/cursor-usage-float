from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from antigravity_usage import (
    AntigravityBucket,
    AntigravityError,
    AntigravityUsage,
    antigravity_bucket_label,
    antigravity_bucket_remaining_percent,
    parse_antigravity_quota,
    parse_antigravity_user_status,
)


def test_parse_antigravity_quota_success():
    payload = {
        "response": {
            "groups": [
                {
                    "displayName": "Gemini Models",
                    "buckets": [
                        {
                            "bucketId": "gemini-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "remainingFraction": 0.25,
                            "resetTime": "2026-11-02T12:00:00Z",
                        }
                    ],
                },
                {
                    "displayName": "Claude and GPT models",
                    "buckets": [
                        {
                            "bucketId": "3p-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "remainingFraction": 0.0,
                            "resetTime": "2026-11-02T12:00:00Z",
                        }
                    ],
                },
            ]
        }
    }
    usage = parse_antigravity_quota(payload)
    assert usage.is_eligible is True
    assert usage.usage_percent == 75.0
    assert usage.gemini_percent == 75.0
    assert usage.claude_gpt_percent == 100.0
    assert usage.next_reset == "2026-11-02T12:00:00Z"
    assert len(usage.buckets) == 2


def test_parse_antigravity_quota_invalid_shape():
    with pytest.raises(AntigravityError):
        parse_antigravity_quota({"foo": "bar"})


def test_parse_antigravity_quota_empty_groups():
    with pytest.raises(AntigravityError):
        parse_antigravity_quota({"response": {"groups": []}})


def test_parse_antigravity_quota_weekly_not_overwritten_by_5h():
    payload = {
        "response": {
            "groups": [
                {
                    "displayName": "Gemini Models",
                    "buckets": [
                        {
                            "bucketId": "gemini-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remainingFraction": 0.7779605,
                            "resetTime": "2026-12-04T10:28:45Z",
                        },
                        {
                            "bucketId": "gemini-5h",
                            "displayName": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remainingFraction": 1,
                            "resetTime": "2026-11-28T08:39:12Z",
                        },
                    ],
                },
                {
                    "displayName": "Claude and GPT models",
                    "buckets": [
                        {
                            "bucketId": "3p-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remainingFraction": 1,
                        },
                        {
                            "bucketId": "3p-5h",
                            "displayName": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remainingFraction": 1,
                        },
                    ],
                },
            ]
        }
    }
    usage = parse_antigravity_quota(payload)
    assert usage.usage_percent == 22.2
    assert usage.gemini_percent == 22.2
    assert usage.claude_gpt_percent == 0.0
    assert usage.next_reset == "2026-12-04T10:28:45Z"
    assert len(usage.buckets) == 4
    assert [antigravity_bucket_label(b) for b in usage.buckets] == [
        "Weekly limit",
        "5h limit",
        "Weekly limit",
        "5h limit",
    ]
    assert antigravity_bucket_remaining_percent(usage.buckets[0]) == 78
    assert antigravity_bucket_remaining_percent(usage.buckets[1]) == 100


def test_parse_antigravity_quota_5h_throttle_surfaces_when_higher():
    payload = {
        "response": {
            "groups": [
                {
                    "displayName": "Gemini Models",
                    "buckets": [
                        {
                            "bucketId": "gemini-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remainingFraction": 0.8,
                            "resetTime": "2026-12-04T10:28:45Z",
                        },
                        {
                            "bucketId": "gemini-5h",
                            "displayName": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remainingFraction": 0.1,
                            "resetTime": "2026-11-28T08:39:12Z",
                        },
                    ],
                }
            ]
        }
    }
    usage = parse_antigravity_quota(payload)
    assert usage.usage_percent == 90.0
    assert usage.gemini_percent == 90.0
    assert usage.next_reset == "2026-11-28T08:39:12Z"


def test_parse_antigravity_user_status():
    payload = {
        "userStatus": {
            "name": "Jon Nifas",
            "email": "jonderecknifas@gmail.com",
            "planStatus": {
                "planInfo": {
                    "planName": "Pro",
                }
            },
        }
    }
    email, name, plan = parse_antigravity_user_status(payload)
    assert email == "jonderecknifas@gmail.com"
    assert name == "Jon Nifas"
    assert plan == "Pro"
    assert parse_antigravity_user_status({}) == (None, None, None)


def test_format_antigravity_subtext_includes_account_and_plan():
    from main import _format_antigravity_subtext

    future = (datetime.now(timezone.utc) + timedelta(days=6, hours=6, minutes=10)).isoformat()
    usage = AntigravityUsage(
        usage_percent=22.2,
        gemini_percent=22.2,
        claude_gpt_percent=0.0,
        next_reset=future,
        plan_name="Pro",
        account_email="jonderecknifas@gmail.com",
        account_name="Jon Nifas",
    )
    text = _format_antigravity_subtext(usage)
    assert "Pro" in text
    assert "jonderecknifas@gmail" in text
    assert "Gemini 22%" in text
    assert "Claude/GPT 0%" in text
    assert "Resets in 6d 6h" in text


def test_antigravity_cache_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import main

    cache_file = tmp_path / "antigravity-usage.json"
    monkeypatch.setattr(main, "_antigravity_cache_path", lambda: cache_file)

    usage = AntigravityUsage(
        usage_percent=22.2,
        gemini_percent=22.2,
        claude_gpt_percent=0.0,
        next_reset="2026-12-04T10:28:45Z",
        plan_name="Pro",
        account_email="jonderecknifas@gmail.com",
        account_name="Jon Nifas",
        buckets=(
            AntigravityBucket(
                bucket_id="gemini-weekly",
                display_name="Weekly Limit Remaining",
                group_name="Gemini Models",
                remaining_fraction=0.7779605,
                usage_percent=22.2,
                reset_time="2026-12-04T10:28:45Z",
                window="weekly",
            ),
        ),
    )
    stamp = datetime(2026, 11, 28, 11, 40, 0)
    main._save_antigravity_cache(usage, stamp)
    loaded = main._load_antigravity_cache()
    assert loaded is not None
    loaded_usage, loaded_stamp = loaded
    assert loaded_stamp == stamp
    assert loaded_usage.usage_percent == 22.2
    assert loaded_usage.plan_name == "Pro"
    assert loaded_usage.account_email == "jonderecknifas@gmail.com"
    assert loaded_usage.account_name == "Jon Nifas"
    assert len(loaded_usage.buckets) == 1
    assert loaded_usage.buckets[0].window == "weekly"
    assert loaded_usage.buckets[0].remaining_fraction == pytest.approx(0.7779605)
