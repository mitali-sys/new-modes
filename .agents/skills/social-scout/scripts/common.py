#!/usr/bin/env python3
"""Shared utilities for social-scout scripts (Python stdlib only)."""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "social-scout/0.1 (+https://github.com/mitali-sys/new-modes)"
SECRET_ENV_KEYS = ("YOUTUBE_API_KEY", "DISCORD_BOT_TOKEN", "X_API_KEY")


def get_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "social-scout"


def get_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "social-scout"


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_config(env_path: Path | None = None) -> dict[str, str]:
    """Load config with precedence: explicit env_path -> ~/.config/social-scout/.env -> OS env."""
    cfg: dict[str, str] = {}
    default_env = get_config_dir() / ".env"
    if default_env.is_file():
        cfg.update(parse_env_file(default_env))
    if env_path and env_path.is_file():
        cfg.update(parse_env_file(env_path))
    for k, v in os.environ.items():
        if v:
            cfg[k] = v
    return cfg


def redact_secrets(text: str, cfg: dict[str, str] | None = None) -> str:
    """Mask any known secret values before logging or printing errors."""
    result = text
    source = cfg or os.environ
    for key in SECRET_ENV_KEYS:
        secret = source.get(key, "")
        if secret and len(secret) >= 6:
            result = result.replace(secret, "[REDACTED]")
    return result


def parse_timestamp(value: str | None) -> dt.datetime | None:
    """Parse ISO-8601, RFC-2822 (RSS/Twitter), or common YYYY-MM-DD strings into UTC datetime."""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None

    # ISO-8601 (handles trailing Z and timezone offsets)
    try:
        iso = text.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        pass

    # RFC-2822 / Twitter createdAt ("Wed Nov 18 21:40:00 +0000 2026")
    try:
        parsed = email.utils.parsedate_to_datetime(text)
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        pass

    for fmt in (
        "%a %b %d %H:%M:%S %z %Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y",
    ):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
        except ValueError:
            continue

    return None


def parse_time_window(
    since: str | None = None,
    until: str | None = None,
    now: dt.datetime | None = None,
) -> tuple[dt.datetime | None, dt.datetime]:
    """Parse human-friendly relative timelines ('1 month', '30d', '2 weeks') or ISO dates."""
    reference = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    until_dt = reference
    if until:
        parsed_until = parse_timestamp(until)
        if parsed_until is None:
            raise ValueError(f"Could not parse --until timestamp: {until!r}")
        # If user passed a date-only string like 2026-11-26, include the full day.
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", until.strip()):
            parsed_until = parsed_until.replace(hour=23, minute=59, second=59)
        until_dt = parsed_until

    if not since:
        return None, until_dt

    raw = since.strip().lower()
    raw = re.sub(r"^(past|last)\s+", "", raw)

    if raw in ("today", "1d", "day"):
        return reference - dt.timedelta(days=1), until_dt
    if raw in ("all", "any", "none"):
        return None, until_dt

    rel_match = re.fullmatch(
        r"(\d+)\s*(h|hr|hrs|hour|hours|d|day|days|w|wk|wks|week|weeks|m|mo|mos|month|months|y|yr|yrs|year|years)",
        raw,
    )
    if rel_match:
        qty = int(rel_match.group(1))
        unit = rel_match.group(2)
        if unit.startswith("h"):
            delta = dt.timedelta(hours=qty)
        elif unit.startswith("d"):
            delta = dt.timedelta(days=qty)
        elif unit.startswith("w"):
            delta = dt.timedelta(weeks=qty)
        elif unit.startswith("m"):
            delta = dt.timedelta(days=qty * 30)
        else:
            delta = dt.timedelta(days=qty * 365)
        return reference - delta, until_dt

    parsed_since = parse_timestamp(since)
    if parsed_since is None:
        raise ValueError(
            f"Could not parse --since timeline {since!r}. "
            "Use formats like '7d', '2 weeks', '1 month', '3 months', or 'YYYY-MM-DD'."
        )
    return parsed_since, until_dt


def to_iso_utc(value: dt.datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def in_time_window(
    ts: dt.datetime | None,
    since_dt: dt.datetime | None,
    until_dt: dt.datetime | None,
) -> bool:
    if ts is None:
        return True
    if since_dt is not None and ts < since_dt:
        return False
    if until_dt is not None and ts > until_dt:
        return False
    return True


class LocalCache:
    """Lightweight SQLite key-value cache with TTL."""

    def __init__(self, db_path: Path | None = None, ttl_hours: float = 6.0) -> None:
        self.db_path = db_path or (get_cache_dir() / "cache.sqlite3")
        self.ttl_seconds = max(0.0, ttl_hours * 3600.0)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )

    @staticmethod
    def make_key(namespace: str, identifier: str) -> str:
        digest = hashlib.sha256(f"{namespace}:{identifier}".encode("utf-8")).hexdigest()
        return f"{namespace}:{digest}"

    def get(self, key: str) -> Any | None:
        if self.ttl_seconds <= 0:
            return None
        now = time.time()
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT value, created_at FROM cache WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        raw_val, created_at = row
        if now - created_at > self.ttl_seconds:
            return None
        try:
            return json.loads(raw_val)
        except json.JSONDecodeError:
            return None

    def set(self, key: str, value: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, created_at) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), time.time()),
            )


def http_get_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    retries: int = 2,
    cfg: dict[str, str] | None = None,
) -> tuple[int, str, dict[str, str]]:
    """Perform a polite HTTP GET with basic 429/5xx backoff and secret redaction."""
    req_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, body, resp_headers
        except urllib.error.HTTPError as err:
            err_body = ""
            try:
                err_body = err.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            if err.code in (429, 500, 502, 503, 504) and attempt < retries:
                retry_after = err.headers.get("Retry-After") if err.headers else None
                sleep_s = min(float(retry_after), 10.0) if retry_after and retry_after.replace(".", "", 1).isdigit() else (1.5 * (attempt + 1))
                time.sleep(sleep_s)
                last_err = err
                continue
            safe_url = redact_secrets(url, cfg)
            safe_body = redact_secrets(err_body, cfg)
            raise RuntimeError(f"HTTP {err.code} for {safe_url}: {safe_body}") from err
        except urllib.error.URLError as err:
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
                last_err = err
                continue
            safe_url = redact_secrets(url, cfg)
            raise RuntimeError(f"Network error for {safe_url}: {err.reason}") from err

    raise RuntimeError(f"Request failed after retries: {last_err}")


def http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    retries: int = 2,
    cfg: dict[str, str] | None = None,
) -> Any:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    _, body, _ = http_get_text(url, headers=req_headers, timeout=timeout, retries=retries, cfg=cfg)
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON returned from {redact_secrets(url, cfg)}: {body[:200]}") from exc


def emit_json(payload: Any, output_path: str | None = None) -> None:
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if output_path:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(rendered + "\n", encoding="utf-8")
        summary = {
            "status": "ok",
            "written_to": str(dest),
            "item_count": len(payload.get("items", [])) if isinstance(payload, dict) and isinstance(payload.get("items"), list) else None,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(rendered)


def fail(message: str, code: int = 1) -> None:
    print(json.dumps({"status": "error", "error": message}, indent=2), file=sys.stderr)
    sys.exit(code)
