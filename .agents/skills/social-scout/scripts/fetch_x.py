#!/usr/bin/env python3
"""Free-first pluggable X (Twitter) connector for social-scout.

Providers (configured via X_PROVIDER or --provider):
  1. fxtwitter     (Default, 100% free, zero API key):
                   - Profile lookup via https://api.fxtwitter.com/<handle>
                   - Recent public feed via https://fxtwitter.com/<handle>/feed.xml
                   - Single post/thread lookup via https://api.fxtwitter.com/<handle>/status/<id>
  2. twitterapi_io (Third-party read API with free starter credits / deep history):
                   - Paginated timeline via /twitter/user/last_tweets
                   - Topic search via /twitter/tweet/advanced_search
  3. rss           (Custom RSS/Atom feed URL template, e.g. RSSHub or RSS.app free plan)
  4. export        (Offline local JSON / X archive tweets.js / text export fallback)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

FXTWITTER_API = "https://api.fxtwitter.com"
FXTWITTER_WEB = "https://fxtwitter.com"


def normalize_handle(raw: str) -> str:
    text = raw.strip()
    if text.startswith("http://") or text.startswith("https://"):
        parsed = urllib.parse.urlparse(text)
        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            raise ValueError(f"Could not extract X handle from URL: {raw}")
        return parts[0].lstrip("@")
    return text.lstrip("@").split("/")[0]


def parse_post_url(url: str) -> tuple[str, str]:
    parsed = urllib.parse.urlparse(url.strip())
    parts = [p for p in parsed.path.split("/") if p]
    if "status" in parts:
        idx = parts.index("status")
        if idx >= 1 and idx + 1 < len(parts):
            return parts[idx - 1].lstrip("@"), parts[idx + 1]
    raise ValueError(f"Expected X post URL like https://x.com/<handle>/status/<id>, got: {url}")


def strip_html(text: str) -> str:
    no_tags = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    no_tags = re.sub(r"<[^>]+>", " ", no_tags)
    return re.sub(r"[ \t]+", " ", html.unescape(no_tags)).strip()


def parse_rss_posts(xml_text: str, handle: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML feed into normalized social-scout post items."""
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []

    # RSS 2.0 (<rss><channel><item>)
    rss_items = root.findall(".//item")
    if rss_items:
        for idx, el in enumerate(rss_items):
            title = (el.findtext("title") or "").strip()
            desc = strip_html(el.findtext("description") or "")
            link = (el.findtext("link") or "").strip()
            guid = (el.findtext("guid") or link or f"rss-{idx + 1}").strip()
            pub_raw = (el.findtext("pubDate") or "").strip()
            pub_dt = common.parse_timestamp(pub_raw)
            text = desc if len(desc) >= len(title) else title
            is_repost = title.lower().startswith("rt by ") or text.startswith("RT @")
            is_reply = title.lower().startswith("r to ") or text.startswith("@")
            id_match = re.search(r"/status/(\d+)", link or guid)
            post_id = id_match.group(1) if id_match else guid
            items.append(
                {
                    "id": post_id,
                    "platform": "x",
                    "title": None,
                    "text": text,
                    "author": f"@{handle}",
                    "channel": f"@{handle}",
                    "published_at": common.to_iso_utc(pub_dt) or pub_raw,
                    "url": link.replace("fxtwitter.com", "x.com") if link else f"https://x.com/{handle}/status/{post_id}",
                    "is_reply": is_reply,
                    "is_repost": is_repost,
                    "metrics": {},
                }
            )
        return items

    # Atom (<feed><entry>)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for idx, entry in enumerate(root.findall("a:entry", ns)):
        title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
        summary = strip_html(
            entry.findtext("a:content", default="", namespaces=ns)
            or entry.findtext("a:summary", default="", namespaces=ns)
            or ""
        )
        link_el = entry.find("a:link", ns)
        link = link_el.attrib.get("href", "") if link_el is not None else ""
        pub_raw = (
            entry.findtext("a:published", default="", namespaces=ns)
            or entry.findtext("a:updated", default="", namespaces=ns)
            or ""
        )
        pub_dt = common.parse_timestamp(pub_raw)
        text = summary or title
        id_match = re.search(r"/status/(\d+)", link)
        post_id = id_match.group(1) if id_match else f"atom-{idx + 1}"
        items.append(
            {
                "id": post_id,
                "platform": "x",
                "title": None,
                "text": text,
                "author": f"@{handle}",
                "channel": f"@{handle}",
                "published_at": common.to_iso_utc(pub_dt) or pub_raw,
                "url": link or f"https://x.com/{handle}/status/{post_id}",
                "is_reply": text.startswith("@"),
                "is_repost": text.startswith("RT @"),
                "metrics": {},
            }
        )
    return items


def fetch_profile(handle: str, provider: str, cfg: dict[str, str]) -> dict[str, Any]:
    clean = normalize_handle(handle)
    if provider == "twitterapi_io":
        api_key = cfg.get("X_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("X_PROVIDER=twitterapi_io requires X_API_KEY in ~/.config/social-scout/.env.")
        base = (cfg.get("X_API_BASE_URL") or "https://api.twitterapi.io").rstrip("/")
        url = f"{base}/twitter/user/info?{urllib.parse.urlencode({'userName': clean})}"
        data = common.http_get_json(url, headers={"X-API-Key": api_key}, cfg=cfg)
        user = data.get("data") or data
        return {
            "handle": f"@{user.get('userName', clean)}",
            "name": user.get("name"),
            "bio": user.get("description"),
            "followers": user.get("followers"),
            "following": user.get("following"),
            "statuses_count": user.get("statusesCount"),
            "url": f"https://x.com/{clean}",
            "provider": provider,
        }

    # Default free zero-key lookup via FxTwitter
    data = common.http_get_json(f"{FXTWITTER_API}/{urllib.parse.quote(clean)}", cfg=cfg)
    user = data.get("user") or {}
    return {
        "handle": f"@{user.get('screen_name', clean)}",
        "name": user.get("name"),
        "bio": user.get("description"),
        "followers": user.get("followers"),
        "following": user.get("following"),
        "statuses_count": user.get("tweets"),
        "url": f"https://x.com/{clean}",
        "provider": "fxtwitter",
    }


def _normalize_twitterapi_tweet(tw: dict[str, Any], default_handle: str) -> dict[str, Any]:
    author = tw.get("author") or {}
    handle = author.get("userName") or default_handle
    ts = common.parse_timestamp(tw.get("createdAt") or tw.get("created_at"))
    is_repost = bool(tw.get("retweeted_tweet")) or str(tw.get("text") or "").startswith("RT @")
    is_reply = bool(tw.get("isReply")) or bool(tw.get("inReplyToId"))
    tw_id = str(tw.get("id") or "")
    return {
        "id": tw_id,
        "platform": "x",
        "title": None,
        "text": (tw.get("text") or "").strip(),
        "author": f"@{handle}",
        "channel": f"@{handle}",
        "published_at": common.to_iso_utc(ts) or tw.get("createdAt"),
        "url": tw.get("url") or f"https://x.com/{handle}/status/{tw_id}",
        "conversation_id": tw.get("conversationId"),
        "is_reply": is_reply,
        "is_repost": is_repost,
        "metrics": {
            "likes": tw.get("likeCount"),
            "reposts": tw.get("retweetCount"),
            "replies": tw.get("replyCount"),
            "views": tw.get("viewCount"),
        },
    }


def fetch_posts_twitterapi_io(
    handle: str,
    since_dt: Any,
    until_dt: Any,
    include_replies: bool,
    limit: int,
    cfg: dict[str, str],
    topic_query: str | None = None,
) -> list[dict[str, Any]]:
    api_key = cfg.get("X_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("X_PROVIDER=twitterapi_io requires X_API_KEY in ~/.config/social-scout/.env.")
    base = (cfg.get("X_API_BASE_URL") or "https://api.twitterapi.io").rstrip("/")
    headers = {"X-API-Key": api_key}

    items: list[dict[str, Any]] = []
    cursor: str | None = None
    max_pages = max(1, (limit // 20) + 2)

    for _ in range(max_pages):
        if len(items) >= limit:
            break
        if topic_query:
            q_parts = [f"from:{handle}", topic_query]
            if since_dt is not None:
                q_parts.append(f"since:{since_dt.strftime('%Y-%m-%d')}")
            if until_dt is not None:
                q_parts.append(f"until:{until_dt.strftime('%Y-%m-%d')}")
            params: dict[str, str] = {"query": " ".join(q_parts), "queryType": "Latest"}
            if cursor:
                params["cursor"] = cursor
            url = f"{base}/twitter/tweet/advanced_search?{urllib.parse.urlencode(params)}"
            data = common.http_get_json(url, headers=headers, cfg=cfg)
            raw_tweets = data.get("tweets") or (data.get("data") or {}).get("tweets") or []
        else:
            params = {
                "userName": handle,
                "includeReplies": "true" if include_replies else "false",
            }
            if cursor:
                params["cursor"] = cursor
            url = f"{base}/twitter/user/last_tweets?{urllib.parse.urlencode(params)}"
            data = common.http_get_json(url, headers=headers, cfg=cfg)
            raw_tweets = (data.get("data") or {}).get("tweets") or data.get("tweets") or []

        if not raw_tweets:
            break

        stop_paging = False
        for tw in raw_tweets:
            norm = _normalize_twitterapi_tweet(tw, handle)
            ts = common.parse_timestamp(norm.get("published_at"))
            if since_dt is not None and ts is not None and ts < since_dt:
                stop_paging = True
                break
            if common.in_time_window(ts, since_dt, until_dt):
                items.append(norm)
                if len(items) >= limit:
                    break

        if stop_paging or not data.get("has_next_page") or not data.get("next_cursor"):
            break
        cursor = str(data["next_cursor"])

    return items


def ingest_x_export(file_path: Path, handle: str | None = None) -> list[dict[str, Any]]:
    """Parse local JSON, X archive tweets.js, or line-based text exports."""
    if not file_path.is_file():
        raise FileNotFoundError(f"X export file not found: {file_path}")
    raw = file_path.read_text(encoding="utf-8", errors="replace").strip()

    # Strip X archive JS assignment prefix ("window.YTD.tweets.part0 = [...]")
    if raw.startswith("window.") and "=" in raw:
        raw = raw.split("=", 1)[1].strip().rstrip(";")

    items: list[dict[str, Any]] = []
    if raw.startswith("[") or raw.startswith("{"):
        parsed = json.loads(raw)
        rows = parsed if isinstance(parsed, list) else (parsed.get("tweets") or parsed.get("items") or parsed.get("data") or [])
        for idx, row in enumerate(rows):
            tw = row.get("tweet", row) if isinstance(row, dict) else {"text": str(row)}
            text = str(tw.get("full_text") or tw.get("text") or "").strip()
            if not text:
                continue
            ts = common.parse_timestamp(tw.get("created_at") or tw.get("createdAt") or tw.get("published_at"))
            tw_id = str(tw.get("id_str") or tw.get("id") or f"x-export-{idx + 1}")
            author = handle or (tw.get("author") if isinstance(tw.get("author"), str) else (tw.get("author") or {}).get("userName")) or "unknown"
            author_clean = author.lstrip("@")
            items.append(
                {
                    "id": tw_id,
                    "platform": "x",
                    "title": None,
                    "text": text,
                    "author": f"@{author_clean}",
                    "channel": f"@{author_clean}",
                    "published_at": common.to_iso_utc(ts),
                    "url": tw.get("url") or f"https://x.com/{author_clean}/status/{tw_id}",
                    "is_reply": bool(tw.get("in_reply_to_status_id_str") or tw.get("isReply") or text.startswith("@")),
                    "is_repost": text.startswith("RT @"),
                    "metrics": {
                        "likes": int(tw["favorite_count"]) if str(tw.get("favorite_count", "")).isdigit() else tw.get("likeCount"),
                        "reposts": int(tw["retweet_count"]) if str(tw.get("retweet_count", "")).isdigit() else tw.get("retweetCount"),
                    },
                }
            )
    else:
        # Plain text fallback separated by blank lines
        blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
        author_clean = (handle or file_path.stem).lstrip("@")
        for idx, block in enumerate(blocks):
            items.append(
                {
                    "id": f"x-txt-{idx + 1}",
                    "platform": "x",
                    "title": None,
                    "text": block,
                    "author": f"@{author_clean}",
                    "channel": f"@{author_clean}",
                    "published_at": None,
                    "url": None,
                    "is_reply": block.startswith("@"),
                    "is_repost": block.startswith("RT @"),
                    "metrics": {},
                }
            )
    return items


def fetch_posts(
    handle: str,
    provider: str,
    since: str | None,
    until: str | None,
    include_replies: bool,
    include_reposts: bool,
    limit: int,
    cfg: dict[str, str],
    topic_query: str | None = None,
    export_file: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    clean = normalize_handle(handle)
    since_dt, until_dt = common.parse_time_window(since, until)

    if dry_run:
        return {
            "status": "dry_run",
            "platform": "x",
            "provider": provider,
            "target": f"@{clean}",
            "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
            "include_replies": include_replies,
            "include_reposts": include_reposts,
            "limit": limit,
            "estimated_cost": "Free ($0)" if provider in ("fxtwitter", "rss", "export") else "Uses third-party read credits",
        }

    notes: list[str] = []
    if provider == "export" or export_file is not None:
        if export_file is None:
            raise RuntimeError("X_PROVIDER=export requires --file <path>.")
        raw_items = ingest_x_export(export_file, clean)
        items = [it for it in raw_items if common.in_time_window(common.parse_timestamp(it.get("published_at")), since_dt, until_dt)]
    elif provider == "twitterapi_io":
        items = fetch_posts_twitterapi_io(clean, since_dt, until_dt, include_replies, limit, cfg, topic_query=topic_query)
    elif provider == "rss":
        template = cfg.get("X_RSS_URL_TEMPLATE", "").strip()
        if not template:
            raise RuntimeError("X_PROVIDER=rss requires X_RSS_URL_TEMPLATE in ~/.config/social-scout/.env.")
        feed_url = template.replace("{handle}", urllib.parse.quote(clean))
        _, xml_text, _ = common.http_get_text(feed_url, cfg=cfg)
        raw_items = parse_rss_posts(xml_text, clean)
        items = [it for it in raw_items if common.in_time_window(common.parse_timestamp(it.get("published_at")), since_dt, until_dt)]
    else:
        # Free zero-key default: FxTwitter public profile feed
        feed_url = f"{FXTWITTER_WEB}/{urllib.parse.quote(clean)}/feed.xml"
        _, xml_text, _ = common.http_get_text(feed_url, cfg=cfg)
        raw_items = parse_rss_posts(xml_text, clean)
        items = [it for it in raw_items if common.in_time_window(common.parse_timestamp(it.get("published_at")), since_dt, until_dt)]
        notes.append(
            "Free FxTwitter RSS covers the account's recent public posts. "
            "For deep multi-month archives, configure X_PROVIDER=twitterapi_io or use --file with a local export."
        )

    if not include_replies:
        items = [it for it in items if not it.get("is_reply")]
    if not include_reposts:
        items = [it for it in items if not it.get("is_repost")]

    items = items[:limit]
    return {
        "status": "ok",
        "platform": "x",
        "provider": "export" if export_file else provider,
        "target": f"@{clean}",
        "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
        "count": len(items),
        "notes": notes,
        "items": items,
    }


def fetch_single_post(url: str, cfg: dict[str, str]) -> dict[str, Any]:
    """Expand a single X post (and quoted tweet/article text) for free via FxTwitter API."""
    handle, status_id = parse_post_url(url)
    data = common.http_get_json(f"{FXTWITTER_API}/{urllib.parse.quote(handle)}/status/{urllib.parse.quote(status_id)}", cfg=cfg)
    tw = data.get("tweet") or {}
    author = tw.get("author") or {}
    quote = tw.get("quote") or {}
    return {
        "status": "ok",
        "platform": "x",
        "provider": "fxtwitter",
        "post": {
            "id": tw.get("id", status_id),
            "author": f"@{author.get('screen_name', handle)}",
            "name": author.get("name"),
            "published_at": common.to_iso_utc(common.parse_timestamp(tw.get("created_at"))) or tw.get("created_at"),
            "text": tw.get("text") or "",
            "url": tw.get("url") or f"https://x.com/{handle}/status/{status_id}",
            "quoted_post": {
                "author": f"@{(quote.get('author') or {}).get('screen_name', '')}",
                "text": quote.get("text"),
                "url": quote.get("url"),
            }
            if quote
            else None,
            "metrics": {
                "likes": tw.get("likes"),
                "reposts": tw.get("retweets"),
                "replies": tw.get("replies"),
                "views": tw.get("views"),
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Free-first X (Twitter) connector for social-scout.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prof = sub.add_parser("profile", help="Fetch public X account metadata.")
    p_prof.add_argument("--handle", required=True)
    p_prof.add_argument("--provider", default=None)
    p_prof.add_argument("--output", default=None)

    p_posts = sub.add_parser("fetch-posts", help="Fetch posts from an X account within a timeline.")
    p_posts.add_argument("--handle", required=True)
    p_posts.add_argument("--provider", default=None, choices=("fxtwitter", "twitterapi_io", "rss", "export"))
    p_posts.add_argument("--since", default="1 month")
    p_posts.add_argument("--until", default=None)
    p_posts.add_argument("--include-replies", action="store_true")
    p_posts.add_argument("--include-reposts", action="store_true")
    p_posts.add_argument("--topic-query", default=None, help="Optional topic query (used by twitterapi_io search).")
    p_posts.add_argument("--file", type=Path, default=None, help="Local export file (.json, tweets.js, .txt).")
    p_posts.add_argument("--limit", type=int, default=100)
    p_posts.add_argument("--dry-run", action="store_true")
    p_posts.add_argument("--output", default=None)

    p_one = sub.add_parser("fetch-post", help="Expand a single X post URL for free via FxTwitter.")
    p_one.add_argument("--url", required=True)
    p_one.add_argument("--output", default=None)

    args = parser.parse_args()
    cfg = common.load_config()
    default_provider = (cfg.get("X_PROVIDER", "fxtwitter") or "fxtwitter").strip().lower()

    try:
        if args.cmd == "profile":
            provider = args.provider or default_provider
            common.emit_json({"status": "ok", "profile": fetch_profile(args.handle, provider, cfg)}, args.output)
        elif args.cmd == "fetch-posts":
            provider = args.provider or default_provider
            res = fetch_posts(
                args.handle,
                provider,
                args.since,
                args.until,
                args.include_replies,
                args.include_reposts,
                args.limit,
                cfg,
                topic_query=args.topic_query,
                export_file=args.file,
                dry_run=args.dry_run,
            )
            common.emit_json(res, args.output)
        elif args.cmd == "fetch-post":
            common.emit_json(fetch_single_post(args.url, cfg), args.output)
    except Exception as exc:
        common.fail(str(exc))


if __name__ == "__main__":
    main()
