#!/usr/bin/env python3
"""Persistent browser-session metadata & run-snapshot manager for social-scout.

Security boundary:
  - Stores ONLY non-secret metadata (platform login status, handle label,
    last-verified timestamp, and persistent browser profile directory path).
  - Actual browser cookies/auth stay strictly inside the local browser's
    --user-data-dir profile (managed by Chrome / Playwright, never read or
    printed into chat).
  - Stores collected Stage-1/Stage-2 research snapshots locally so follow-up
    questions reuse prior data without re-logging in or re-scraping.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

VALID_PLATFORMS = ("x", "youtube", "discord")
VALID_STATUSES = ("connected", "expired", "not_connected")


def get_browser_profile_dir() -> Path:
    override = os.environ.get("SOCIAL_SCOUT_BROWSER_PROFILE", "").strip()
    if override:
        return Path(override).expanduser()
    return common.get_config_dir() / "browser-profile"


def get_session_state_path() -> Path:
    return common.get_config_dir() / "session-state.json"


def get_snapshots_dir() -> Path:
    return common.get_cache_dir() / "snapshots"


def _default_state() -> dict[str, Any]:
    profile_dir = get_browser_profile_dir()
    return {
        "schema_version": 1,
        "browser_profile_dir": str(profile_dir),
        "platforms": {
            p: {
                "status": "not_connected",
                "account_label": None,
                "last_verified_at": None,
                "runtime": None,
            }
            for p in VALID_PLATFORMS
        },
        "last_snapshot_id": None,
    }


def load_state(state_path: Path | None = None) -> dict[str, Any]:
    path = state_path or get_session_state_path()
    state = _default_state()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state["browser_profile_dir"] = loaded.get("browser_profile_dir") or state["browser_profile_dir"]
                state["last_snapshot_id"] = loaded.get("last_snapshot_id")
                loaded_platforms = loaded.get("platforms") or {}
                for p in VALID_PLATFORMS:
                    if isinstance(loaded_platforms.get(p), dict):
                        state["platforms"][p].update(loaded_platforms[p])
        except json.JSONDecodeError:
            pass
    profile_path = Path(state["browser_profile_dir"]).expanduser()
    state["browser_profile_exists"] = profile_path.is_dir()
    return state


def save_state(state: dict[str, Any], state_path: Path | None = None) -> Path:
    path = state_path or get_session_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {
        "schema_version": 1,
        "browser_profile_dir": state.get("browser_profile_dir") or str(get_browser_profile_dir()),
        "platforms": state.get("platforms") or _default_state()["platforms"],
        "last_snapshot_id": state.get("last_snapshot_id"),
    }
    path.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def mark_platform(
    platform: str,
    status: str,
    account_label: str | None = None,
    runtime: str | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    if platform not in VALID_PLATFORMS:
        raise ValueError(f"Unsupported platform {platform!r}; expected one of {VALID_PLATFORMS}.")
    if status not in VALID_STATUSES:
        raise ValueError(f"Unsupported status {status!r}; expected one of {VALID_STATUSES}.")

    state = load_state(state_path)
    entry = state["platforms"][platform]
    entry["status"] = status
    if account_label is not None:
        entry["account_label"] = account_label.strip() or None
    if runtime is not None:
        entry["runtime"] = runtime.strip() or None
    if status == "connected":
        entry["last_verified_at"] = common.to_iso_utc(dt.datetime.now(dt.timezone.utc))
    elif status == "not_connected":
        entry["last_verified_at"] = None
        entry["account_label"] = None

    profile_dir = Path(state["browser_profile_dir"]).expanduser()
    profile_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(profile_dir, 0o700)
    except OSError:
        pass

    save_state(state, state_path)
    return load_state(state_path)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40] or "run"


def save_snapshot(
    input_file: Path,
    platform: str,
    target: str,
    topic: str,
    state_path: Path | None = None,
    snapshots_dir: Path | None = None,
) -> dict[str, Any]:
    if not input_file.is_file():
        raise FileNotFoundError(f"Input JSON file not found: {input_file}")
    payload = json.loads(input_file.read_text(encoding="utf-8"))

    snap_dir = snapshots_dir or get_snapshots_dir()
    snap_dir.mkdir(parents=True, exist_ok=True)

    now_iso = common.to_iso_utc(dt.datetime.now(dt.timezone.utc)) or ""
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshot_id = f"{stamp}_{platform}_{_slugify(target)}"
    dest = snap_dir / f"{snapshot_id}.json"

    envelope = {
        "snapshot_id": snapshot_id,
        "saved_at": now_iso,
        "platform": platform,
        "target": target,
        "topic": topic,
        "data": payload,
    }
    dest.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    state = load_state(state_path)
    state["last_snapshot_id"] = snapshot_id
    save_state(state, state_path)

    return {
        "status": "ok",
        "snapshot_id": snapshot_id,
        "saved_to": str(dest),
        "saved_at": now_iso,
    }


def list_snapshots(snapshots_dir: Path | None = None, limit: int = 10) -> dict[str, Any]:
    snap_dir = snapshots_dir or get_snapshots_dir()
    if not snap_dir.is_dir():
        return {"status": "ok", "count": 0, "snapshots": []}
    files = sorted(snap_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    rows = []
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
            items = (doc.get("data") or {}).get("items") if isinstance(doc.get("data"), dict) else None
            rows.append(
                {
                    "snapshot_id": doc.get("snapshot_id", f.stem),
                    "saved_at": doc.get("saved_at"),
                    "platform": doc.get("platform"),
                    "target": doc.get("target"),
                    "topic": doc.get("topic"),
                    "item_count": len(items) if isinstance(items, list) else None,
                    "path": str(f),
                }
            )
        except Exception:
            continue
    return {"status": "ok", "count": len(rows), "snapshots": rows}


def load_snapshot(
    snapshot_id: str | None = None,
    state_path: Path | None = None,
    snapshots_dir: Path | None = None,
) -> dict[str, Any]:
    snap_dir = snapshots_dir or get_snapshots_dir()
    target_id = snapshot_id
    if not target_id:
        state = load_state(state_path)
        target_id = state.get("last_snapshot_id")
    if not target_id:
        raise FileNotFoundError("No saved snapshots found yet.")

    path = snap_dir / f"{target_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Snapshot not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage persistent browser-session metadata & research snapshots.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show persistent browser profile path and connected platform status.")

    p_mark = sub.add_parser("mark", help="Record platform browser login state (no secrets stored).")
    p_mark.add_argument("--platform", required=True, choices=VALID_PLATFORMS)
    p_mark.add_argument("--status", required=True, choices=VALID_STATUSES)
    p_mark.add_argument("--account", default=None, help="Optional display handle/name (e.g. @alice).")
    p_mark.add_argument("--runtime", default=None, help="Optional runtime label (e.g. antigravity-browser, playwright-mcp, cloud-browser-mcp).")

    p_save = sub.add_parser("save-snapshot", help="Cache collected items so follow-up questions don't re-fetch.")
    p_save.add_argument("--input", required=True, type=Path)
    p_save.add_argument("--platform", required=True, choices=VALID_PLATFORMS)
    p_save.add_argument("--target", required=True)
    p_save.add_argument("--topic", required=True)

    p_list = sub.add_parser("list-snapshots", help="List recent cached research snapshots.")
    p_list.add_argument("--limit", type=int, default=10)

    p_load = sub.add_parser("load-snapshot", help="Load a cached research snapshot (defaults to most recent).")
    p_load.add_argument("--id", default=None)
    p_load.add_argument("--output", default=None)

    sub.add_parser("reset", help="Reset session-state metadata (does not delete browser cookies).")

    args = parser.parse_args()
    try:
        if args.cmd == "status":
            common.emit_json({"status": "ok", "session": load_state()})
        elif args.cmd == "mark":
            updated = mark_platform(args.platform, args.status, account_label=args.account, runtime=args.runtime)
            common.emit_json({"status": "ok", "session": updated})
        elif args.cmd == "save-snapshot":
            common.emit_json(save_snapshot(args.input, args.platform, args.target, args.topic))
        elif args.cmd == "list-snapshots":
            common.emit_json(list_snapshots(limit=args.limit))
        elif args.cmd == "load-snapshot":
            common.emit_json(load_snapshot(args.id), args.output)
        elif args.cmd == "reset":
            save_state(_default_state())
            common.emit_json({"status": "ok", "session": load_state()})
    except Exception as exc:
        common.fail(str(exc))


if __name__ == "__main__":
    main()
