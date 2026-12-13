"""Persisted LAYOUT settings for the Cursor usage floater."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from cursor_usage import GrokBotUsage, PlanUsage
from antigravity_usage import ANTIGRAVITY_WINDOW_OPTIONS, AntigravityUsage
from codex_usage import CodexUsage
from opencode_usage import DEFAULT_DAILY_TOKEN_BUDGET, OpenCodeUsage
from sync_status import record_sync_error, record_sync_success

DENSITY_OPTIONS = ("full", "compact", "minimal")
METRIC_OPTIONS = (
    "total",
    "auto",
    "api",
    "worst",
    "pace",
    "grok",
    "antigravity",
    "codex",
    "opencode",
)

# Never copied to the shared sync folder (tokens / per-PC paths).
LOCAL_ONLY_SETTINGS = (
    "secondary_cursor_token_file",
    "grok_app_token_file",
)


@dataclass
class AppSettings:
    density: str = "full"  # full | compact | minimal
    always_on_top: bool = True
    hide_on_fullscreen: bool = True
    click_through: bool = False
    show_header: bool = True
    show_reset_countdown: bool = True
    show_stale_badge: bool = True
    show_total: bool = True
    show_token_usage: bool = True
    show_other_models: bool = False
    show_pace: bool = False
    show_grok_bot: bool = True
    show_antigravity: bool = True
    antigravity_quota_window: str = "weekly"  # weekly | 5h | max
    show_codex: bool = True
    show_opencode: bool = True
    # OpenCode publishes no plan quota, so usage is a % of this daily token
    # allowance (input + output + reasoning + cache tokens).
    opencode_token_budget: int = DEFAULT_DAILY_TOKEN_BUDGET
    minimized_metric: str = "total"  # total | auto | api | worst | pace | grok
    start_minimized: bool = False  # open hidden (pill) on launch
    start_with_windows: bool = False
    # Shared folder for pace-history.json + settings.json (e.g. Google Drive).
    # Empty = local APPDATA only. Path itself stays machine-local (Drive letter may differ).
    pace_sync_folder: str = ""
    # What's New: last release the user acknowledged (see version.json).
    last_seen_version: str = ""
    # Second Cursor account bar (token read from local file, not live login).
    show_dual_cursor: bool = False
    cursor_primary_label: str = ""
    cursor_secondary_label: str = ""
    secondary_cursor_token_file: str = ""
    auto_label_from_email: bool = True
    remember_previous_cursor_login: bool = True
    show_grok_premium: bool = True
    grok_app_token_file: str = ""
    # Tray balloon when the Grok login expires (click opens grok login).
    notify_grok_relogin: bool = True
    # JonOS: auto save_progress when remaining quota ≤ threshold (via tools/hooks/jonos_usage_autosave.py).
    jonos_vault_path: str = ""
    jonos_usage_save_enabled: bool = True
    jonos_usage_remaining_threshold: float = 5.0
    jonos_active_repo: str = ""


def default_settings_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return Path.home() / ".cursor-usage-float" / "settings.json"
    return Path(appdata) / "cursor-usage-float" / "settings.json"


def resolve_sync_settings_path(sync_folder: str) -> Path | None:
    """Return shared settings.json under sync folder, or None if unset."""
    folder = (sync_folder or "").strip().strip('"')
    if not folder:
        return None
    return Path(folder).expanduser() / "settings.json"


def _normalize(data: dict[str, Any]) -> AppSettings:
    defaults = AppSettings()
    values: dict[str, Any] = {}
    for f in fields(AppSettings):
        if f.name not in data:
            values[f.name] = getattr(defaults, f.name)
            continue
        raw = data[f.name]
        if f.name == "last_seen_version":
            values[f.name] = str(raw).strip() if raw is not None else ""
            continue
        if f.name == "jonos_usage_remaining_threshold":
            try:
                values[f.name] = float(raw)
            except (TypeError, ValueError):
                values[f.name] = defaults.jonos_usage_remaining_threshold
            continue
        if f.name in ("jonos_vault_path", "jonos_active_repo"):
            values[f.name] = str(raw).strip() if raw is not None else ""
            continue
        if f.name == "jonos_usage_save_enabled":
            values[f.name] = bool(raw) if isinstance(raw, bool) else defaults.jonos_usage_save_enabled
            continue
        expected = type(getattr(defaults, f.name))
        if not isinstance(raw, expected):
            values[f.name] = getattr(defaults, f.name)
            continue
        values[f.name] = raw

    if values["density"] not in DENSITY_OPTIONS:
        values["density"] = defaults.density
    if values["minimized_metric"] not in METRIC_OPTIONS:
        values["minimized_metric"] = defaults.minimized_metric
    if values["antigravity_quota_window"] not in ANTIGRAVITY_WINDOW_OPTIONS:
        values["antigravity_quota_window"] = defaults.antigravity_quota_window
    if isinstance(values["opencode_token_budget"], bool) or (
        values["opencode_token_budget"] < 100_000
    ):
        values["opencode_token_budget"] = defaults.opencode_token_budget
    settings = AppSettings(**values)
    ensure_usage_section_visible(settings)
    return settings


def ensure_usage_section_visible(settings: AppSettings) -> AppSettings:
    """Keep at least one of Total / Today's pace visible; align pill metric."""
    if not settings.show_total and not settings.show_pace:
        settings.show_total = True
    if settings.minimized_metric == "pace" and not settings.show_pace:
        settings.minimized_metric = "total"
    elif settings.minimized_metric == "grok" and not settings.show_grok_bot:
        settings.minimized_metric = "total" if settings.show_total else "pace"
    elif settings.minimized_metric == "antigravity" and not settings.show_antigravity:
        settings.minimized_metric = "total" if settings.show_total else "pace"
    elif settings.minimized_metric == "codex" and not settings.show_codex:
        settings.minimized_metric = "total" if settings.show_total else "pace"
    elif settings.minimized_metric == "opencode" and not settings.show_opencode:
        settings.minimized_metric = "total" if settings.show_total else "pace"
    elif (
        settings.minimized_metric
        not in ("pace", "grok", "antigravity", "codex", "opencode")
        and not settings.show_total
        and settings.show_pace
    ):
        settings.minimized_metric = "pace"
    return settings


def effective_pill_metric(settings: AppSettings) -> str:
    """Pill metric respecting which usage sections are enabled."""
    metric = settings.minimized_metric
    if metric == "pace":
        if settings.show_pace:
            return "pace"
        return "total"
    if metric == "grok":
        if settings.show_grok_bot:
            return "grok"
        if settings.show_pace:
            return "pace"
        return "total"
    if metric == "antigravity":
        if settings.show_antigravity:
            return "antigravity"
        if settings.show_pace:
            return "pace"
        return "total"
    if metric == "codex":
        if settings.show_codex:
            return "codex"
        if settings.show_pace:
            return "pace"
        return "total"
    if metric == "opencode":
        if settings.show_opencode:
            return "opencode"
        if settings.show_pace:
            return "pace"
        return "total"
    if not settings.show_total and settings.show_pace:
        return "pace"
    return metric


def _read_settings_file(settings_path: Path) -> AppSettings:
    if not settings_path.is_file():
        return AppSettings()
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppSettings()
    if not isinstance(payload, dict):
        return AppSettings()
    return _normalize(payload)


def _write_settings_file(
    settings_path: Path,
    settings: AppSettings,
    *,
    for_sync: bool = False,
) -> None:
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(settings)
    if for_sync:
        for key in LOCAL_ONLY_SETTINGS:
            payload.pop(key, None)
    settings_path.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )


def load_settings(path: Path | None = None) -> AppSettings:
    """
    Load settings.

    If ``path`` is given, read only that file (tests / explicit).
    If omitted, read local APPDATA settings, then overlay shared sync copy
    when ``pace_sync_folder`` is set. The local ``pace_sync_folder`` always wins
    so each PC can point at its own Drive path.
    """
    if path is not None:
        return _read_settings_file(path)

    local = _read_settings_file(default_settings_path())
    shared_path = resolve_sync_settings_path(local.pace_sync_folder)
    if shared_path is None or not shared_path.is_file():
        return local

    synced = _read_settings_file(shared_path)
    synced.pace_sync_folder = local.pace_sync_folder
    for key in LOCAL_ONLY_SETTINGS:
        setattr(synced, key, getattr(local, key))
    return synced


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    """
    Save settings.

    If ``path`` is given, write only that file.
    If omitted, write local APPDATA and also the shared sync copy when set.
    """
    if path is not None:
        _write_settings_file(path, settings)
        return

    _write_settings_file(default_settings_path(), settings)
    shared_path = resolve_sync_settings_path(settings.pace_sync_folder)
    if shared_path is not None:
        try:
            _write_settings_file(shared_path, settings, for_sync=True)
            record_sync_success()
        except OSError as exc:
            # Google Drive / OneDrive can be offline or expose a temporarily
            # unavailable virtual path. Local settings must remain usable.
            record_sync_error(str(exc))


def seed_settings_if_needed(source: Path, destination: Path) -> bool:
    """Copy settings to destination when missing. Returns True if copied."""
    if destination.is_file() or not source.is_file() or source == destination:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    return True


def resolve_minimized_percent(
    usage: PlanUsage,
    metric: str,
    grok: GrokBotUsage | None = None,
    antigravity: AntigravityUsage | None = None,
    codex: CodexUsage | None = None,
    opencode: OpenCodeUsage | None = None,
) -> float:
    if metric == "auto":
        return usage.auto_percent
    if metric == "api":
        return usage.api_percent
    if metric == "worst":
        return max(usage.auto_percent, usage.api_percent)
    if metric == "grok":
        if grok is not None and grok.is_eligible:
            return grok.usage_percent
        return usage.auto_percent
    if metric == "antigravity":
        if antigravity is not None and antigravity.is_eligible:
            return antigravity.usage_percent
        return usage.auto_percent
    if metric == "codex":
        if codex is not None and codex.is_eligible:
            return codex.usage_percent
        return usage.auto_percent
    if metric == "opencode":
        if opencode is not None and opencode.is_eligible:
            return opencode.usage_percent
        return usage.auto_percent
    # "total" and "pace" fallback: Cursor Models pool (dashboard primary bar)
    return usage.auto_percent


def format_percent(value: float) -> str:
    """Always show one decimal place (e.g. 42.9%)."""
    value = max(0.0, min(100.0, float(value)))
    return f"{value:.1f}%"


def format_cursor_usage_percent(value: float) -> str:
    """Cursor Models only: one decimal place (e.g. 15.1%)."""
    return format_percent(value)


def format_usage_percent(value: float) -> str:
    """Whole percent for non-Cursor pools (10.6 → 11%)."""
    value = max(0.0, min(100.0, float(value)))
    return f"{int(value + 0.5)}%"


def effective_click_through(click_through: bool, settings_open: bool) -> bool:
    """Click-through is soft-disabled while Settings is open."""
    return bool(click_through) and not bool(settings_open)


def cursor_primary_bar_label(settings: AppSettings) -> str:
    label = (settings.cursor_primary_label or "").strip()
    return label or "Grok Build"


def cursor_secondary_bar_label(settings: AppSettings) -> str:
    label = (settings.cursor_secondary_label or "").strip()
    return label or "Grok Build (2)"
