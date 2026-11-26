#!/usr/bin/env python3
"""Preflight checker for social-scout: reports browser session state, cached snapshots, and script fallbacks without leaking secrets."""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import session_state


def check_preflight(env_path: Path | None = None) -> dict:
    cfg = common.load_config(env_path)
    config_dir = common.get_config_dir()
    goals_path = config_dir / "goals.md"
    env_file = env_path or (config_dir / ".env")

    browser_state = session_state.load_state()
    snapshots = session_state.list_snapshots(limit=5)
    has_npx = shutil.which("npx") is not None

    yt_key = bool(cfg.get("YOUTUBE_API_KEY", "").strip())
    has_yt_transcript_lib = importlib.util.find_spec("youtube_transcript_api") is not None
    has_yt_dlp = shutil.which("yt-dlp") is not None

    discord_bot = bool(cfg.get("DISCORD_BOT_TOKEN", "").strip())
    discord_export_dir = cfg.get("DISCORD_EXPORT_DIR", "").strip()
    discord_export_dir_exists = bool(discord_export_dir and Path(discord_export_dir).expanduser().is_dir())

    x_provider = (cfg.get("X_PROVIDER", "fxtwitter") or "fxtwitter").strip().lower()
    x_api_key = bool(cfg.get("X_API_KEY", "").strip())
    x_rss_template = bool(cfg.get("X_RSS_URL_TEMPLATE", "").strip())

    x_ready = True
    x_note = "Free zero-key FxTwitter mode active (profile lookup, recent public feed, single post/thread lookup)."
    if x_provider == "twitterapi_io":
        x_ready = x_api_key
        x_note = (
            "Third-party TwitterAPI.io read API configured (deep timeline pagination enabled)."
            if x_api_key
            else "X_PROVIDER=twitterapi_io requires X_API_KEY in ~/.config/social-scout/.env."
        )
    elif x_provider == "rss":
        x_ready = x_rss_template
        x_note = (
            "Custom RSS/Atom feed template configured."
            if x_rss_template
            else "X_PROVIDER=rss requires X_RSS_URL_TEMPLATE in ~/.config/social-scout/.env."
        )
    elif x_provider == "export":
        x_ready = True
        x_note = "Local X export/archive ingestion mode active."

    return {
        "status": "ok",
        "config_dir": str(config_dir),
        "env_file_present": env_file.is_file(),
        "goals_profile": {
            "present": goals_path.is_file(),
            "path": str(goals_path),
        },
        "browser_session": {
            "recommended_primary_mode": True,
            "profile_dir": browser_state["browser_profile_dir"],
            "profile_dir_exists": browser_state["browser_profile_exists"],
            "npx_available_for_playwright_mcp": has_npx,
            "platforms": browser_state["platforms"],
            "last_snapshot_id": browser_state.get("last_snapshot_id"),
            "recent_snapshots_count": snapshots["count"],
            "note": (
                "If a Browser Agent or Playwright/Cloud Browser MCP tool is available in this chat, "
                "use Persistent Browser-Session Mode first (zero API keys; login stays saved in profile_dir)."
            ),
        },
        "platforms": {
            "youtube": {
                "ready": True,
                "mode": "data_api_v3" if yt_key else "rss_fallback_only",
                "api_key_configured": yt_key,
                "transcript_backends": {
                    "youtube_transcript_api": has_yt_transcript_lib,
                    "yt_dlp": has_yt_dlp,
                    "stdlib_fallback": True,
                },
                "note": (
                    "Full multi-month channel history enabled via YouTube Data API v3."
                    if yt_key
                    else "Zero-key RSS fallback works for latest ~15 videos; use Browser-Session Mode (no key) or optional free YOUTUBE_API_KEY for full multi-month timelines."
                ),
            },
            "discord": {
                "ready": True,
                "bot_mode": {
                    "configured": discord_bot,
                    "note": (
                        "Read-only Bot token configured for servers where your bot is invited."
                        if discord_bot
                        else "Not configured. Use Browser-Session Mode (no key), Export Mode, or optional DISCORD_BOT_TOKEN."
                    ),
                },
                "export_mode": {
                    "ready": True,
                    "export_dir": discord_export_dir or None,
                    "export_dir_exists": discord_export_dir_exists,
                    "note": "Always available for external community servers via exported .json/.csv/.md/.txt channel logs.",
                },
            },
            "x": {
                "ready": x_ready,
                "provider": x_provider,
                "api_key_configured": x_api_key,
                "note": x_note,
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Check social-scout prerequisites, browser session state, and providers.")
    parser.add_argument("--env-file", type=Path, default=None, help="Optional path to an explicit .env file.")
    args = parser.parse_args()
    common.emit_json(check_preflight(args.env_file))


if __name__ == "__main__":
    main()
