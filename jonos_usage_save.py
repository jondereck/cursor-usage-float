"""Cursor Usage Float → JonOS auto-save when quota ≤ threshold (copy beside main.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def resolve_jonos_vault(settings) -> Path | None:
    explicit = (getattr(settings, "jonos_vault_path", None) or "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_dir() and (p / "AGENTS.md").is_file():
            return p.resolve()
    sync = (getattr(settings, "pace_sync_folder", None) or "").strip()
    if sync:
        base = Path(sync).expanduser()
        for rel in (
            Path(".backup") / "JonOS",
            Path("My Drive") / ".backup" / "JonOS",
            Path("JonOS"),
        ):
            cand = (base / rel).resolve()
            if (cand / "AGENTS.md").is_file():
                return cand
        parent = base.parent
        for name in (".backup/JonOS", "JonOS"):
            cand = (parent / name).resolve()
            if (cand / "AGENTS.md").is_file():
                return cand
    return None


def _pythonw() -> str:
    return sys.executable


def trigger_usage_autosave(
    settings,
    *,
    slot: str,
    used_percent: float,
    cycle: str = "",
    repo: str = "",
) -> dict:
    """Spawn jonos_usage_autosave.py (non-blocking). Returns parse result or {spawned: True}."""
    if not getattr(settings, "jonos_usage_save_enabled", True):
        return {"ok": True, "skipped": True, "reason": "disabled in settings"}
    threshold = float(getattr(settings, "jonos_usage_remaining_threshold", 5.0))
    remaining = 100.0 - float(used_percent)
    if remaining > threshold + 0.05:
        return {"ok": True, "skipped": True, "reason": "above threshold", "remaining": remaining}

    vault = resolve_jonos_vault(settings)
    if vault is None:
        return {"ok": False, "error": "jonos_vault_path not set and vault not found from pace_sync_folder"}

    script = vault / "tools" / "hooks" / "jonos_usage_autosave.py"
    if not script.is_file():
        return {"ok": False, "error": f"missing {script.name} in vault"}

    active_repo = (repo or getattr(settings, "jonos_active_repo", "") or "").strip()
    cmd = [
        _pythonw(),
        str(script),
        "--slot",
        slot,
        "--used-percent",
        str(round(float(used_percent), 2)),
        "--threshold-remaining",
        str(threshold),
    ]
    if cycle:
        cmd.extend(["--cycle", cycle])
    if active_repo:
        cmd.extend(["--repo", active_repo])

    env = os.environ.copy()
    env["JONOS_VAULT"] = str(vault)
    if active_repo:
        env["JONOS_ACTIVE_REPO"] = active_repo

    try:
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd,
            cwd=str(vault),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            proc.kill()
            return {"ok": False, "error": "jonos_usage_autosave timed out"}
        text = (out or b"").decode("utf-8", errors="replace").strip()
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"ok": proc.returncode == 0, "raw": text, "stderr": (err or b"").decode()[:500]}
        return {"ok": proc.returncode == 0, "returncode": proc.returncode}
    except OSError as e:
        return {"ok": False, "error": str(e)}


def collect_usage_triggers(
    *,
    cursor_auto: float | None,
    cursor_api: float | None,
    grok_bot: float | None,
    grok_app: float | None,
    antigravity_usage_percent: float | None,
    antigravity_buckets: list[tuple[str, float]] | None,
    codex: float | None,
    opencode: float | None,
    antigravity_reset: str | None = None,
) -> list[tuple[str, float, str]]:
    """(slot, used_percent, cycle_key) for each metric to check."""
    out: list[tuple[str, float, str]] = []
    cycle = (antigravity_reset or "").strip()

    def add(slot: str, pct: float | None, cyc: str = "") -> None:
        if pct is None:
            return
        out.append((slot, float(pct), cyc or slot))

    add("cursor_auto", cursor_auto)
    add("cursor_api", cursor_api)
    add("grok_bot", grok_bot)
    add("grok_app", grok_app)
    add("codex", codex)
    add("opencode", opencode)
    add("antigravity", antigravity_usage_percent, cycle or "antigravity")
    for bucket_id, pct in antigravity_buckets or []:
        add(f"antigravity:{bucket_id}", pct, bucket_id or cycle)

    return out


def maybe_autosave_all(settings, triggers: list[tuple[str, float, str]]) -> None:
    for slot, used, cycle in triggers:
        trigger_usage_autosave(settings, slot=slot, used_percent=used, cycle=cycle)