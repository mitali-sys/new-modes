#!/usr/bin/env python3
"""Dual-mode Discord connector for social-scout.

Mode 1 (Bot Mode — Official Discord REST API v10):
  - For servers you own/admin or where admins invite your read-only Bot.
  - Commands: list-guilds, list-channels, fetch-messages (Snowflake pagination).

Mode 2 (Export Fallback Mode — ToS-Compliant):
  - For external community servers where you are a regular member.
  - Command: ingest-export (supports DiscordChatExporter JSON, generic JSON,
    CSV, Markdown, and copy-pasted Discord chat logs) with timeline filtering.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_EPOCH_MS = 1420070400000

CHANNEL_TYPE_NAMES = {
    0: "text",
    2: "voice",
    4: "category",
    5: "announcement",
    10: "announcement_thread",
    11: "public_thread",
    12: "private_thread",
    15: "forum",
    16: "media",
}


def datetime_to_snowflake(value: dt.datetime) -> str:
    """Convert a UTC datetime into a Discord Snowflake ID for range pagination."""
    ms = int(value.astimezone(dt.timezone.utc).timestamp() * 1000)
    delta = max(0, ms - DISCORD_EPOCH_MS)
    return str(delta << 22)


def snowflake_to_datetime(snowflake: str | int) -> dt.datetime:
    ms = (int(snowflake) >> 22) + DISCORD_EPOCH_MS
    return dt.datetime.fromtimestamp(ms / 1000.0, tz=dt.timezone.utc)


def _bot_headers(cfg: dict[str, str]) -> dict[str, str]:
    token = cfg.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "DISCORD_BOT_TOKEN is not set in ~/.config/social-scout/.env. "
            "For servers where you can invite a read-only Bot, configure DISCORD_BOT_TOKEN; "
            "for external community servers, use `ingest-export --file <export_path>`."
        )
    return {"Authorization": f"Bot {token}"}


def list_guilds(cfg: dict[str, str]) -> dict[str, Any]:
    headers = _bot_headers(cfg)
    guilds = common.http_get_json(f"{DISCORD_API_BASE}/users/@me/guilds", headers=headers, cfg=cfg)
    cleaned = [
        {
            "id": g.get("id"),
            "name": g.get("name"),
            "owner": g.get("owner", False),
        }
        for g in guilds
    ]
    return {"status": "ok", "platform": "discord", "mode": "bot", "count": len(cleaned), "guilds": cleaned}


def list_channels(guild_id: str, cfg: dict[str, str]) -> dict[str, Any]:
    headers = _bot_headers(cfg)
    raw_channels = common.http_get_json(f"{DISCORD_API_BASE}/guilds/{guild_id}/channels", headers=headers, cfg=cfg)

    categories = {c["id"]: c.get("name", "") for c in raw_channels if c.get("type") == 4}
    channels = []
    for ch in raw_channels:
        ctype = ch.get("type", -1)
        if ctype in (0, 5, 15, 16):
            channels.append(
                {
                    "id": ch.get("id"),
                    "name": ch.get("name"),
                    "type": CHANNEL_TYPE_NAMES.get(ctype, str(ctype)),
                    "category": categories.get(ch.get("parent_id", ""), None),
                    "topic": (ch.get("topic") or "")[:200] or None,
                    "position": ch.get("position", 0),
                }
            )
    channels.sort(key=lambda c: (c["category"] or "", c["position"]))

    # Also include active threads if permitted
    threads = []
    try:
        active = common.http_get_json(f"{DISCORD_API_BASE}/guilds/{guild_id}/threads/active", headers=headers, cfg=cfg)
        for th in active.get("threads") or []:
            threads.append(
                {
                    "id": th.get("id"),
                    "name": th.get("name"),
                    "parent_id": th.get("parent_id"),
                    "type": CHANNEL_TYPE_NAMES.get(th.get("type", 11), "thread"),
                }
            )
    except Exception:
        pass

    return {
        "status": "ok",
        "platform": "discord",
        "mode": "bot",
        "guild_id": guild_id,
        "channel_count": len(channels),
        "thread_count": len(threads),
        "channels": channels,
        "active_threads": threads,
    }


def fetch_messages_bot(
    channel_id: str,
    since: str | None,
    until: str | None,
    limit: int,
    cfg: dict[str, str],
    guild_id: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    since_dt, until_dt = common.parse_time_window(since, until)
    if dry_run:
        return {
            "status": "dry_run",
            "platform": "discord",
            "mode": "bot",
            "channel_id": channel_id,
            "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
            "limit": limit,
            "max_api_pages": (limit + 99) // 100,
        }

    headers = _bot_headers(cfg)
    # Try to fetch channel metadata for human-readable channel name & guild_id
    channel_name = channel_id
    try:
        ch_meta = common.http_get_json(f"{DISCORD_API_BASE}/channels/{channel_id}", headers=headers, cfg=cfg)
        channel_name = ch_meta.get("name") or channel_id
        guild_id = guild_id or ch_meta.get("guild_id")
    except Exception:
        pass

    items: list[dict[str, Any]] = []
    before_id = datetime_to_snowflake(until_dt + dt.timedelta(seconds=1))
    stop_paging = False

    while len(items) < limit and not stop_paging:
        batch_size = min(100, limit - len(items))
        qs = urllib.parse.urlencode({"limit": batch_size, "before": before_id})
        batch = common.http_get_json(
            f"{DISCORD_API_BASE}/channels/{channel_id}/messages?{qs}",
            headers=headers,
            cfg=cfg,
        )
        if not batch:
            break

        for msg in batch:
            ts = common.parse_timestamp(msg.get("timestamp"))
            if since_dt is not None and ts is not None and ts < since_dt:
                stop_paging = True
                break
            if not common.in_time_window(ts, since_dt, until_dt):
                continue

            author_obj = msg.get("author") or {}
            author_name = author_obj.get("global_name") or author_obj.get("username") or "unknown"
            content = (msg.get("content") or "").strip()

            # Include embed titles/descriptions so announcement bots aren't blank
            embed_parts = []
            for emb in msg.get("embeds") or []:
                e_title = (emb.get("title") or "").strip()
                e_desc = (emb.get("description") or "").strip()
                if e_title or e_desc:
                    embed_parts.append(f"{e_title}: {e_desc}".strip(": "))
            full_text = "\n".join(p for p in [content, *embed_parts] if p)
            if not full_text and not msg.get("attachments"):
                continue

            msg_id = msg.get("id")
            url = (
                f"https://discord.com/channels/{guild_id}/{channel_id}/{msg_id}"
                if guild_id and msg_id
                else None
            )
            ref_id = (msg.get("message_reference") or {}).get("message_id")
            reaction_count = sum(int(r.get("count", 0)) for r in (msg.get("reactions") or []))

            items.append(
                {
                    "id": msg_id,
                    "platform": "discord",
                    "title": None,
                    "text": full_text,
                    "author": author_name,
                    "channel": f"#{channel_name}",
                    "published_at": common.to_iso_utc(ts) or msg.get("timestamp"),
                    "url": url,
                    "reply_to": ref_id,
                    "metrics": {
                        "reactions": reaction_count,
                        "attachments": len(msg.get("attachments") or []),
                    },
                }
            )

        before_id = batch[-1]["id"]
        if len(batch) < batch_size:
            break

    return {
        "status": "ok",
        "platform": "discord",
        "mode": "bot",
        "target": {"guild_id": guild_id, "channel_id": channel_id, "channel_name": f"#{channel_name}"},
        "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
        "count": len(items),
        "items": items,
    }


def _parse_export_json(raw_text: str, default_channel: str) -> tuple[str, list[dict[str, Any]]]:
    data = json.loads(raw_text)
    channel_name = default_channel
    guild_id = None
    channel_id = None

    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        # DiscordChatExporter JSON schema
        ch = data.get("channel") or {}
        guild = data.get("guild") or {}
        channel_name = ch.get("name") or default_channel
        channel_id = ch.get("id")
        guild_id = guild.get("id")
        raw_msgs = data["messages"]
    elif isinstance(data, list):
        raw_msgs = data
    else:
        raise ValueError("Unsupported JSON export structure: expected object with 'messages' or a JSON array.")

    items: list[dict[str, Any]] = []
    for idx, msg in enumerate(raw_msgs):
        if not isinstance(msg, dict):
            continue
        author_field = msg.get("author")
        if isinstance(author_field, dict):
            author = author_field.get("nickname") or author_field.get("name") or author_field.get("username") or "unknown"
        else:
            author = str(author_field or msg.get("username") or "unknown")

        text = str(msg.get("content") or msg.get("text") or "").strip()
        ts_raw = msg.get("timestamp") or msg.get("published_at") or msg.get("date")
        ts = common.parse_timestamp(str(ts_raw)) if ts_raw else None
        msg_id = str(msg.get("id") or f"export-{idx + 1}")
        url = msg.get("url") or (
            f"https://discord.com/channels/{guild_id}/{channel_id}/{msg_id}"
            if guild_id and channel_id and msg.get("id")
            else None
        )
        ref = msg.get("reference") or msg.get("message_reference") or {}
        reply_to = ref.get("messageId") or ref.get("message_id")
        reactions = sum(int(r.get("count", 0)) for r in (msg.get("reactions") or []) if isinstance(r, dict))

        if not text:
            continue
        items.append(
            {
                "id": msg_id,
                "platform": "discord",
                "title": None,
                "text": text,
                "author": author,
                "channel": f"#{channel_name.lstrip('#')}",
                "published_at": common.to_iso_utc(ts),
                "url": url,
                "reply_to": reply_to,
                "metrics": {"reactions": reactions},
            }
        )
    return channel_name, items


def _parse_export_csv(raw_text: str, default_channel: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(raw_text))
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(reader):
        lowered = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        text = lowered.get("content") or lowered.get("message") or lowered.get("text") or ""
        if not text:
            continue
        author = lowered.get("author") or lowered.get("username") or lowered.get("user") or "unknown"
        ts_raw = lowered.get("date") or lowered.get("timestamp") or lowered.get("created_at") or ""
        ts = common.parse_timestamp(ts_raw)
        channel = lowered.get("channel") or default_channel
        items.append(
            {
                "id": lowered.get("id") or lowered.get("messageid") or f"csv-{idx + 1}",
                "platform": "discord",
                "title": None,
                "text": text,
                "author": author,
                "channel": f"#{channel.lstrip('#')}",
                "published_at": common.to_iso_utc(ts),
                "url": lowered.get("url") or None,
                "reply_to": None,
                "metrics": {},
            }
        )
    return items


def _parse_export_text(raw_text: str, default_channel: str) -> list[dict[str, Any]]:
    """Parse common copy-pasted or plain-text/Markdown Discord logs."""
    items: list[dict[str, Any]] = []
    # Pattern 1: [2026-11-10 14:22] username: message
    bracket_re = re.compile(r"^\[(?P<ts>[^\]]+)\]\s*(?P<author>[^:]{1,60}):\s*(?P<text>.+)$")
    # Pattern 2: username — 2026-11-10 14:22 (Discord desktop copy-paste header)
    dash_header_re = re.compile(r"^(?P<author>[^\n—-]{1,60})\s+[—-]\s+(?P<ts>\d{1,4}[-/]\d{1,2}[-/]\d{1,4}[^\n]*)$")

    current: dict[str, Any] | None = None
    lines = raw_text.splitlines()
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        m1 = bracket_re.match(stripped)
        if m1:
            if current and current["text"]:
                items.append(current)
            ts = common.parse_timestamp(m1.group("ts"))
            current = {
                "id": f"txt-{len(items) + 1}",
                "platform": "discord",
                "title": None,
                "text": m1.group("text").strip(),
                "author": m1.group("author").strip(),
                "channel": f"#{default_channel.lstrip('#')}",
                "published_at": common.to_iso_utc(ts),
                "url": None,
                "reply_to": None,
                "metrics": {},
            }
            continue

        m2 = dash_header_re.match(stripped)
        if m2:
            if current and current["text"]:
                items.append(current)
            ts = common.parse_timestamp(m2.group("ts"))
            current = {
                "id": f"txt-{len(items) + 1}",
                "platform": "discord",
                "title": None,
                "text": "",
                "author": m2.group("author").strip(),
                "channel": f"#{default_channel.lstrip('#')}",
                "published_at": common.to_iso_utc(ts),
                "url": None,
                "reply_to": None,
                "metrics": {},
            }
            continue

        if current is not None:
            current["text"] = f"{current['text']}\n{stripped}".strip()
        else:
            # Unstructured fallback paragraph
            current = {
                "id": f"txt-{idx + 1}",
                "platform": "discord",
                "title": None,
                "text": stripped,
                "author": "unknown",
                "channel": f"#{default_channel.lstrip('#')}",
                "published_at": None,
                "url": None,
                "reply_to": None,
                "metrics": {},
            }

    if current and current["text"]:
        items.append(current)
    return items


def ingest_export(
    file_path: Path,
    since: str | None,
    until: str | None,
    channel_override: str | None,
    limit: int,
) -> dict[str, Any]:
    if not file_path.is_file():
        raise FileNotFoundError(f"Export file not found: {file_path}")

    since_dt, until_dt = common.parse_time_window(since, until)
    raw_text = file_path.read_text(encoding="utf-8", errors="replace")
    default_channel = channel_override or file_path.stem

    suffix = file_path.suffix.lower()
    if suffix == ".json":
        channel_name, parsed_items = _parse_export_json(raw_text, default_channel)
    elif suffix == ".csv":
        channel_name = default_channel
        parsed_items = _parse_export_csv(raw_text, default_channel)
    else:
        channel_name = default_channel
        parsed_items = _parse_export_text(raw_text, default_channel)

    filtered = []
    for item in parsed_items:
        ts = common.parse_timestamp(item.get("published_at"))
        if common.in_time_window(ts, since_dt, until_dt):
            filtered.append(item)

    filtered.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    filtered = filtered[:limit]

    return {
        "status": "ok",
        "platform": "discord",
        "mode": "export_fallback",
        "target": {
            "source_file": str(file_path),
            "channel_name": f"#{channel_name.lstrip('#')}",
        },
        "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
        "total_in_file": len(parsed_items),
        "count": len(filtered),
        "items": filtered,
    }


def list_exports(cfg: dict[str, str], directory: str | None = None) -> dict[str, Any]:
    raw_dir = directory or cfg.get("DISCORD_EXPORT_DIR", "").strip()
    if not raw_dir:
        return {
            "status": "ok",
            "mode": "export_fallback",
            "export_dir": None,
            "files": [],
            "note": "No DISCORD_EXPORT_DIR configured; pass any .json/.csv/.md/.txt file directly to ingest-export --file.",
        }
    base = Path(raw_dir).expanduser()
    if not base.is_dir():
        return {"status": "ok", "mode": "export_fallback", "export_dir": str(base), "files": [], "note": "Directory does not exist yet."}
    allowed = {".json", ".csv", ".md", ".txt"}
    files = sorted(
        [str(p) for p in base.iterdir() if p.is_file() and p.suffix.lower() in allowed],
        key=lambda p: Path(p).stat().st_mtime,
        reverse=True,
    )
    return {"status": "ok", "mode": "export_fallback", "export_dir": str(base), "count": len(files), "files": files[:30]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Dual-mode Discord connector (Bot Mode + Export Fallback Mode).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_g = sub.add_parser("list-guilds", help="[Bot Mode] List servers accessible to your read-only Bot.")
    p_g.add_argument("--output", default=None)

    p_c = sub.add_parser("list-channels", help="[Bot Mode] List text/announcement/forum channels & active threads.")
    p_c.add_argument("--guild-id", required=True)
    p_c.add_argument("--output", default=None)

    p_m = sub.add_parser("fetch-messages", help="[Bot Mode] Fetch messages from a channel within a timeline.")
    p_m.add_argument("--channel-id", required=True)
    p_m.add_argument("--guild-id", default=None)
    p_m.add_argument("--since", default="1 month")
    p_m.add_argument("--until", default=None)
    p_m.add_argument("--limit", type=int, default=200)
    p_m.add_argument("--dry-run", action="store_true")
    p_m.add_argument("--output", default=None)

    p_e = sub.add_parser("ingest-export", help="[Export Mode] Parse exported .json/.csv/.md/.txt Discord logs.")
    p_e.add_argument("--file", required=True, type=Path)
    p_e.add_argument("--channel-name", default=None)
    p_e.add_argument("--since", default="1 month")
    p_e.add_argument("--until", default=None)
    p_e.add_argument("--limit", type=int, default=500)
    p_e.add_argument("--output", default=None)

    p_le = sub.add_parser("list-exports", help="[Export Mode] List files in DISCORD_EXPORT_DIR.")
    p_le.add_argument("--dir", default=None)

    args = parser.parse_args()
    cfg = common.load_config()

    try:
        if args.cmd == "list-guilds":
            common.emit_json(list_guilds(cfg), args.output)
        elif args.cmd == "list-channels":
            common.emit_json(list_channels(args.guild_id, cfg), args.output)
        elif args.cmd == "fetch-messages":
            common.emit_json(
                fetch_messages_bot(
                    args.channel_id,
                    args.since,
                    args.until,
                    args.limit,
                    cfg,
                    guild_id=args.guild_id,
                    dry_run=args.dry_run,
                ),
                args.output,
            )
        elif args.cmd == "ingest-export":
            common.emit_json(
                ingest_export(args.file, args.since, args.until, args.channel_name, args.limit),
                args.output,
            )
        elif args.cmd == "list-exports":
            common.emit_json(list_exports(cfg, args.dir))
    except Exception as exc:
        common.fail(str(exc))


if __name__ == "__main__":
    main()
