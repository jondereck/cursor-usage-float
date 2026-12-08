# AI Usage — app icon refresh design

Date: 2026-12-08
Project: Cursor-Usage-Float (repo `cursor-usage-float`, app renamed to "AI Usage" in v1.3.0)

## Problem

The app was renamed from "Cursor Usage Float" to "AI Usage" in commit `b751d49` (v1.3.0): title, tray tip, window label, and docs all say "AI Usage". The app icon was not part of that change. `assets/app.ico` still shows three plain usage bars that read as a single-provider usage chart, not the broader multi-provider "AI Usage" app.

## Goal

Refresh the app identity icon so it matches the new name while keeping the usage metaphor and remaining legible at Windows tray size.

## Scope

- **In:** Replace `assets/app.ico` with a new multi-resolution `.ico` (16/32/48 frames).
- **Out:** No changes to provider marks (`assets/cursor-mark.png`, `grok-mark.png`, `xai-mark.*`, `antigravity-mark.png`, `codex-mark.png`, `opencode-mark.png`), no changes to `.py` files, `build.bat`, or `AIUsageFloat.spec` — they already reference `assets/app.ico`. No rebuild of `dist/` required unless the user asks.

## Chosen direction: Bars + Spark

Selected by the user from three visual options (Bars + Spark, A Monogram, Orbit nodes).

- Rounded-square tile filled charcoal `#1C1917`, corner radius ~22% of the tile.
- Three horizontal rounded bars, left-aligned, in this order and palette:
  1. green `#4ADE80` (longest)
  2. lime `#84CC16` (shortest)
  3. orange `#F59E0B` (longest)
- A small cream `#F7F6F3` four-point spark in the top-right of the tile, clear of the bars.
- Colors come from `theme.py` tokens (BG/CARD/TEXT and the usage-bar ramp); no new palette.

Rationale: keeps continuity with the current icon and the "usage" meaning, works at 16px, and adds an AI cue without turning the icon into a generic letterform. The spark must be large enough to survive 16px downscaling; if it disappears, simplify it to a solid diamond rather than adding detail.

## Implementation

1. Use the **logo-design** skill to produce the master mark (SVG/PNG) from this spec.
2. Export a Windows `.ico` containing 16×16, 32×32, and 48×48 frames from the master (Pillow is already available in the project venv).
3. Write the result to `assets/app.ico`, preserving the existing path so no code or build-script changes are needed.

## Verification

- Open the new `.ico` and visually inspect 16px, 32px, and 48px frames; confirm bars and spark remain distinct at 16px.
- Confirm `git diff --stat` shows only `assets/app.ico` changed (plus this spec).
- No Python test run is required for an asset-only change; optionally rebuild the exe if the user wants the packaged binary updated.

## Decision log

- User picked "App icon lang" scope (not full rebrand, not master files only).
- User picked "Bars + Spark" direction and approved this design.
