"""Fetch Antigravity usage and quota from the local language server."""

from __future__ import annotations

import json
import re
import ssl
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import psutil

ANTIGRAVITY_WINDOW_OPTIONS = ("weekly", "5h", "max")


class AntigravityError(Exception):
    """Raised when Antigravity quota cannot be fetched or parsed."""


@dataclass(frozen=True)
class AntigravityBucket:
    bucket_id: str
    display_name: str
    group_name: str
    remaining_fraction: float
    usage_percent: float
    reset_time: str | None = None
    window: str | None = None


@dataclass(frozen=True)
class AntigravityUsage:
    """Antigravity weekly quota pool (Gemini & 3P models)."""

    usage_percent: float
    gemini_percent: float | None = None
    claude_gpt_percent: float | None = None
    next_reset: str | None = None
    plan_name: str | None = None
    account_email: str | None = None
    account_name: str | None = None
    is_eligible: bool = True
    buckets: tuple[AntigravityBucket, ...] = ()


_cached_port: int | None = None
_cached_csrf: str | None = None
_cached_scheme: str | None = None

_ssl_context = ssl.create_default_context()
_ssl_context.check_hostname = False
_ssl_context.verify_mode = ssl.CERT_NONE


def antigravity_bucket_label(bucket: AntigravityBucket) -> str:
    """Short window label matching Antigravity's Usage popover ('Weekly limit', '5h limit')."""
    win = (bucket.window or "").strip().lower()
    bid = bucket.bucket_id.lower()
    disp = bucket.display_name.lower()
    if win == "weekly" or "weekly" in bid or "weekly" in disp:
        return "Weekly limit"
    if win == "5h" or "5h" in bid or "five hour" in disp or "5-hour" in disp:
        return "5h limit"
    return bucket.display_name or bucket.bucket_id or "Quota"


def antigravity_bucket_remaining_percent(bucket: AntigravityBucket) -> int:
    """Whole percent remaining (matches Antigravity's '78% left' / '100% left')."""
    return max(0, min(100, int(round(bucket.remaining_fraction * 100.0))))


def _infer_bucket_window(raw_window: object, bucket_id: str, display_name: str) -> str | None:
    text = str(raw_window or "").strip().lower()
    if text:
        return text
    bid = bucket_id.lower()
    disp = display_name.lower()
    if "weekly" in bid or "weekly" in disp:
        return "weekly"
    if "5h" in bid or "five hour" in disp or "5-hour" in disp:
        return "5h"
    return None


def _pick_group_for_window(
    group_buckets: list[AntigravityBucket],
    window: str = "weekly",
) -> tuple[float | None, str | None]:
    """Return (usage_percent, reset_time) for a model group under the chosen window."""
    if not group_buckets:
        return None, None
    mode = (window or "weekly").strip().lower()
    if mode == "5h":
        chosen = next((b for b in group_buckets if b.window == "5h"), None)
        if chosen is None:
            chosen = next((b for b in group_buckets if b.window == "weekly"), None)
    elif mode == "max":
        chosen = max(
            group_buckets,
            key=lambda b: (b.usage_percent, 1 if b.window == "weekly" else 0),
        )
    else:
        chosen = next((b for b in group_buckets if b.window == "weekly"), None)
    governing = chosen if chosen is not None else max(
        group_buckets,
        key=lambda b: b.usage_percent,
    )
    reset = governing.reset_time or next((b.reset_time for b in group_buckets if b.reset_time), None)
    return governing.usage_percent, reset


def _pick_group_summary(group_buckets: list[AntigravityBucket]) -> tuple[float | None, str | None]:
    """Return (weekly_usage_percent, weekly_reset_time) for a model group."""
    return _pick_group_for_window(group_buckets, "weekly")


def _split_antigravity_groups(
    buckets: tuple[AntigravityBucket, ...] | list[AntigravityBucket],
) -> tuple[list[AntigravityBucket], list[AntigravityBucket]]:
    gemini_buckets: list[AntigravityBucket] = []
    claude_buckets: list[AntigravityBucket] = []
    for bucket in buckets:
        bid = bucket.bucket_id.lower()
        grp_name = bucket.group_name.lower()
        if "gemini" in bid or "gemini" in grp_name:
            gemini_buckets.append(bucket)
        elif "3p" in bid or "claude" in grp_name or "gpt" in grp_name:
            claude_buckets.append(bucket)
    return gemini_buckets, claude_buckets


def resolve_antigravity_window(
    usage: AntigravityUsage,
    window: str = "weekly",
) -> AntigravityUsage:
    """Re-score AntigravityUsage for the selected quota window ('weekly', '5h', or 'max')."""
    if not usage.buckets:
        return usage
    gemini_buckets, claude_buckets = _split_antigravity_groups(usage.buckets)
    gemini_pct, gemini_reset = _pick_group_for_window(gemini_buckets, window)
    claude_pct, claude_reset = _pick_group_for_window(claude_buckets, window)
    earliest_reset = gemini_reset or claude_reset or next(
        (b.reset_time for b in usage.buckets if b.reset_time), None
    )
    primary_pct = gemini_pct if gemini_pct is not None else usage.buckets[0].usage_percent
    return replace(
        usage,
        usage_percent=primary_pct,
        gemini_percent=gemini_pct,
        claude_gpt_percent=claude_pct,
        next_reset=earliest_reset,
    )


def parse_antigravity_quota(payload: dict[str, Any]) -> AntigravityUsage:
    """Parse RetrieveUserQuotaSummary JSON into AntigravityUsage."""
    response = payload.get("response")
    if not isinstance(response, dict):
        # Fallback if wrapped differently
        response = payload

    groups = response.get("groups")
    if not isinstance(groups, list) or not groups:
        raise AntigravityError("Antigravity quota response has no groups.")

    buckets: list[AntigravityBucket] = []
    gemini_buckets: list[AntigravityBucket] = []
    claude_buckets: list[AntigravityBucket] = []

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        grp_name = str(grp.get("displayName") or "")
        for b in grp.get("buckets", []):
            if not isinstance(b, dict):
                continue
            bucket_id = str(b.get("bucketId") or "")
            disp_name = str(b.get("displayName") or "")
            rem_frac = float(b.get("remainingFraction", 1.0))
            rem_frac = max(0.0, min(1.0, rem_frac))
            pct = round((1.0 - rem_frac) * 100.0, 1)
            reset = str(b.get("resetTime") or "") or None
            window = _infer_bucket_window(b.get("window"), bucket_id, disp_name)

            bucket = AntigravityBucket(
                bucket_id=bucket_id,
                display_name=disp_name,
                group_name=grp_name,
                remaining_fraction=rem_frac,
                usage_percent=pct,
                reset_time=reset,
                window=window,
            )
            buckets.append(bucket)

            if "gemini" in bucket_id.lower() or "gemini" in grp_name.lower():
                gemini_buckets.append(bucket)
            elif (
                "3p" in bucket_id.lower()
                or "claude" in grp_name.lower()
                or "gpt" in grp_name.lower()
            ):
                claude_buckets.append(bucket)

    if not buckets:
        raise AntigravityError("No quota buckets found in Antigravity response.")

    gemini_pct, gemini_reset = _pick_group_summary(gemini_buckets)
    claude_pct, claude_reset = _pick_group_summary(claude_buckets)
    earliest_reset = gemini_reset or claude_reset or next(
        (b.reset_time for b in buckets if b.reset_time), None
    )

    # Primary usage: Gemini models if available, otherwise first bucket
    primary_pct = gemini_pct if gemini_pct is not None else buckets[0].usage_percent

    return AntigravityUsage(
        usage_percent=primary_pct,
        gemini_percent=gemini_pct,
        claude_gpt_percent=claude_pct,
        next_reset=earliest_reset,
        is_eligible=True,
        buckets=tuple(buckets),
    )


def parse_antigravity_user_status(
    payload: dict[str, Any],
) -> tuple[str | None, str | None, str | None]:
    """Extract (account_email, account_name, plan_name) from GetUserStatus JSON."""
    status = payload.get("userStatus")
    if not isinstance(status, dict):
        return None, None, None
    email = str(status.get("email") or "").strip() or None
    name = str(status.get("name") or "").strip() or None
    plan_status = status.get("planStatus")
    plan_name: str | None = None
    if isinstance(plan_status, dict):
        plan_info = plan_status.get("planInfo")
        if isinstance(plan_info, dict):
            plan_name = str(plan_info.get("planName") or "").strip() or None
    return email, name, plan_name


def _request_endpoint(
    port: int,
    csrf: str,
    method: str,
    timeout: float = 3.0,
    scheme: str = "https",
) -> dict[str, Any]:
    import urllib.request

    url = f"{scheme}://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService/{method}"
    req = urllib.request.Request(
        url,
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "x-codeium-csrf-token": csrf,
            "Connect-Protocol-Version": "1",
        },
    )
    with urllib.request.urlopen(req, context=_ssl_context, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _request_quota_summary(
    port: int,
    csrf: str,
    timeout: float = 3.0,
    scheme: str = "https",
) -> dict[str, Any]:
    return _request_endpoint(
        port, csrf, "RetrieveUserQuotaSummary", timeout=timeout, scheme=scheme
    )


def _request_user_status(
    port: int,
    csrf: str,
    timeout: float = 2.0,
    scheme: str = "https",
) -> dict[str, Any]:
    return _request_endpoint(
        port, csrf, "GetUserStatus", timeout=timeout, scheme=scheme
    )


def _daemon_dir() -> Path:
    return Path.home() / ".gemini" / "antigravity" / "daemon"


def _load_daemon_hub_entries(
    running_pids: set[int],
    daemon_dir: Path | None = None,
) -> list[tuple[int, str, list[tuple[int, str]]]]:
    """Read Antigravity 2.36.0+ daemon hub_*.json files for running language_server PIDs.

    Returns a list of (pid, csrf_token, preferred_endpoints) sorted newest-first.
    """
    base = daemon_dir if daemon_dir is not None else _daemon_dir()
    if not base.is_dir():
        return []

    files: list[tuple[float, Path]] = []
    try:
        for entry in base.glob("hub_*.json"):
            try:
                files.append((entry.stat().st_mtime, entry))
            except OSError:
                continue
    except OSError:
        return []

    files.sort(key=lambda item: item[0], reverse=True)
    results: list[tuple[int, str, list[tuple[int, str]]]] = []
    for _, path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        try:
            pid = int(data.get("pid") or 0)
        except (TypeError, ValueError):
            continue
        csrf = str(data.get("csrfToken") or "").strip()
        if pid <= 0 or not csrf or pid not in running_pids:
            continue
        preferred: list[tuple[int, str]] = []
        for key, scheme in (("httpsPort", "https"), ("httpPort", "http")):
            try:
                port = int(data.get(key) or 0)
            except (TypeError, ValueError):
                port = 0
            if 1 <= port <= 65535:
                preferred.append((port, scheme))
        results.append((pid, csrf, preferred))
    return results


def _discover_language_server(
    daemon_dir: Path | None = None,
) -> tuple[int, str, str]:
    """Find the language server's PID, CSRF token, and working local quota endpoint."""
    running_pids: set[int] = set()
    cmdline_servers: dict[int, str] = {}
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (proc.info.get("name") or "").lower() != "language_server.exe":
                continue
            pid = int(proc.info["pid"])
            running_pids.add(pid)
            cmdline = " ".join(proc.info.get("cmdline") or [])
            match = re.search(r"--csrf_token(?:=|\s+)([a-f0-9\-]+)", cmdline)
            if match:
                cmdline_servers[pid] = match.group(1)
        except (psutil.AccessDenied, psutil.NoSuchProcess, TypeError, ValueError):
            continue

    # Prefer Antigravity 2.36.0+ daemon hub_*.json metadata, then fall back to CLI --csrf_token.
    servers: list[tuple[int, str, list[tuple[int, str]]]] = []
    seen_pids: set[int] = set()
    for pid, csrf, preferred in _load_daemon_hub_entries(running_pids, daemon_dir=daemon_dir):
        servers.append((pid, csrf, preferred))
        seen_pids.add(pid)
    for pid, csrf in cmdline_servers.items():
        if pid not in seen_pids:
            servers.append((pid, csrf, []))

    if not servers:
        raise AntigravityError("Antigravity language_server.exe is not running or its CSRF token is unavailable.")

    deadline = time.monotonic() + 5.0
    last_ports: list[int] = []
    while time.monotonic() < deadline:
        ports: list[int] = []
        for pid, csrf, preferred in servers:
            for port, scheme in preferred:
                if port not in ports:
                    ports.append(port)
                try:
                    _request_quota_summary(port, csrf, timeout=1.0, scheme=scheme)
                    return port, csrf, scheme
                except Exception:
                    continue

            try:
                connections = psutil.Process(pid).net_connections(kind="tcp")
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
            for connection in connections:
                if not connection.laddr:
                    continue
                if connection.status not in (
                    psutil.CONN_LISTEN,
                    psutil.CONN_NONE,
                    psutil.CONN_ESTABLISHED,
                ):
                    continue
                address = connection.laddr.ip
                if address not in ("127.0.0.1", "0.0.0.0", "::1", "::"):
                    continue
                port = connection.laddr.port
                if 1 <= port <= 65535 and port not in ports:
                    ports.append(port)
                    for scheme in ("https", "http"):
                        try:
                            _request_quota_summary(port, csrf, timeout=1.0, scheme=scheme)
                            return port, csrf, scheme
                        except Exception:
                            continue

        last_ports = ports

        time.sleep(0.25)

    if not last_ports:
        raise AntigravityError(
            f"No listening ports found for language_server PID {servers[-1][0]} after waiting."
        )
    raise AntigravityError(f"Could not connect to Antigravity on ports {last_ports}.")


def _fetch_from_server(port: int, csrf: str, scheme: str) -> AntigravityUsage:
    data = _request_quota_summary(port, csrf, timeout=3.0, scheme=scheme)
    usage = parse_antigravity_quota(data)
    try:
        user_data = _request_user_status(port, csrf, timeout=2.0, scheme=scheme)
        email, name, plan_name = parse_antigravity_user_status(user_data)
    except Exception:
        email, name, plan_name = None, None, None
    if email is None and name is None and plan_name is None:
        return usage
    return AntigravityUsage(
        usage_percent=usage.usage_percent,
        gemini_percent=usage.gemini_percent,
        claude_gpt_percent=usage.claude_gpt_percent,
        next_reset=usage.next_reset,
        plan_name=plan_name,
        account_email=email,
        account_name=name,
        is_eligible=usage.is_eligible,
        buckets=usage.buckets,
    )


def fetch_antigravity_usage() -> AntigravityUsage:
    """Fetch current Antigravity quota usage, using cached port/CSRF if valid."""
    global _cached_port, _cached_csrf, _cached_scheme

    if _cached_port is not None and _cached_csrf is not None and _cached_scheme is not None:
        try:
            return _fetch_from_server(_cached_port, _cached_csrf, _cached_scheme)
        except Exception:
            _cached_port = None
            _cached_csrf = None
            _cached_scheme = None

    port, csrf, scheme = _discover_language_server()
    _cached_port = port
    _cached_csrf = csrf
    _cached_scheme = scheme

    return _fetch_from_server(port, csrf, scheme)
