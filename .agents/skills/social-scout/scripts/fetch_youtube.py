#!/usr/bin/env python3
"""YouTube connector for social-scout.

Supports:
  - Full multi-month channel history via free YouTube Data API v3 (quota-efficient
    uploads playlist traversal: ~1 unit per 50 videos instead of 100 units/search).
  - Zero-key fallback via YouTube public Atom RSS feed (latest ~15 videos).
  - Multi-backend transcript fetching: youtube-transcript-api -> yt-dlp -> stdlib
    watch-page timedtext fallback, cached locally in SQLite.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

YT_API_BASE = "https://www.googleapis.com/youtube/v3"
ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def parse_iso8601_duration_seconds(duration: str | None) -> int | None:
    """Parse ISO-8601 duration like PT1H2M30S or PT58S into total seconds."""
    if not duration:
        return None
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration.strip())
    if not m:
        return None
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_youtube_target(target: str) -> dict[str, str]:
    """Identify whether target is a channel ID (UC...), @handle, custom URL, or playlist."""
    raw = target.strip()
    if raw.startswith("UC") and len(raw) >= 20 and "/" not in raw:
        return {"kind": "channel_id", "value": raw}
    if raw.startswith("@"):
        return {"kind": "handle", "value": raw}

    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if "list" in qs and parsed.path.rstrip("/") == "/playlist":
            return {"kind": "playlist_id", "value": qs["list"][0]}
        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            raise ValueError(f"Could not extract channel identifier from URL: {target}")
        if parts[0].startswith("@"):
            return {"kind": "handle", "value": parts[0]}
        if parts[0] == "channel" and len(parts) >= 2:
            return {"kind": "channel_id", "value": parts[1]}
        if parts[0] in ("c", "user") and len(parts) >= 2:
            return {"kind": "username", "value": parts[1]}
        return {"kind": "handle", "value": f"@{parts[0]}"}

    return {"kind": "handle", "value": f"@{raw.lstrip('@')}"}


def resolve_channel_id_without_key(target_info: dict[str, str], cfg: dict[str, str]) -> dict[str, Any]:
    """Resolve channel ID and title from public channel HTML without requiring an API key."""
    if target_info["kind"] == "channel_id":
        cid = target_info["value"]
        return {"channel_id": cid, "title": cid, "url": f"https://www.youtube.com/channel/{cid}", "mode": "rss_fallback"}

    if target_info["kind"] == "handle":
        url = f"https://www.youtube.com/{target_info['value']}"
    else:
        url = f"https://www.youtube.com/user/{target_info['value']}"

    _, body, _ = common.http_get_text(url, cfg=cfg)
    cid_match = re.search(r'"channelId"\s*:\s*"(UC[a-zA-Z0-9_-]{18,})"', body) or re.search(
        r'https://www\.youtube\.com/channel/(UC[a-zA-Z0-9_-]{18,})', body
    )
    if not cid_match:
        raise RuntimeError(
            f"Could not resolve channel ID for {target_info['value']} without YOUTUBE_API_KEY. "
            "Pass a UC... channel ID or configure a free YOUTUBE_API_KEY."
        )
    cid = cid_match.group(1)
    title_match = re.search(r'<meta\s+property="og:title"\s+content="([^"]+)"', body)
    title = html.unescape(title_match.group(1)) if title_match else target_info["value"]
    return {
        "channel_id": cid,
        "title": title,
        "url": f"https://www.youtube.com/channel/{cid}",
        "mode": "rss_fallback",
    }


def resolve_channel(target: str, cfg: dict[str, str]) -> dict[str, Any]:
    target_info = parse_youtube_target(target)
    api_key = cfg.get("YOUTUBE_API_KEY", "").strip()

    if target_info["kind"] == "playlist_id":
        return {
            "channel_id": None,
            "playlist_id": target_info["value"],
            "title": f"Playlist {target_info['value']}",
            "url": f"https://www.youtube.com/playlist?list={target_info['value']}",
            "mode": "data_api_v3" if api_key else "rss_fallback",
        }

    if not api_key:
        return resolve_channel_id_without_key(target_info, cfg)

    params: dict[str, str] = {
        "part": "snippet,contentDetails,statistics",
        "key": api_key,
    }
    if target_info["kind"] == "channel_id":
        params["id"] = target_info["value"]
    elif target_info["kind"] == "handle":
        params["forHandle"] = target_info["value"].lstrip("@")
    else:
        params["forUsername"] = target_info["value"]

    url = f"{YT_API_BASE}/channels?{urllib.parse.urlencode(params)}"
    data = common.http_get_json(url, cfg=cfg)
    items = data.get("items") or []
    if not items and target_info["kind"] == "username":
        # Retry as forHandle
        params.pop("forUsername", None)
        params["forHandle"] = target_info["value"]
        url = f"{YT_API_BASE}/channels?{urllib.parse.urlencode(params)}"
        data = common.http_get_json(url, cfg=cfg)
        items = data.get("items") or []

    if not items:
        raise RuntimeError(f"YouTube channel not found for target: {target}")

    ch = items[0]
    snippet = ch.get("snippet") or {}
    stats = ch.get("statistics") or {}
    uploads_id = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    return {
        "channel_id": ch.get("id"),
        "title": snippet.get("title"),
        "handle": snippet.get("customUrl"),
        "description": (snippet.get("description") or "")[:400],
        "uploads_playlist_id": uploads_id,
        "video_count": int(stats["videoCount"]) if "videoCount" in stats else None,
        "subscriber_count": int(stats["subscriberCount"]) if stats.get("subscriberCount") else None,
        "url": f"https://www.youtube.com/channel/{ch.get('id')}",
        "mode": "data_api_v3",
    }


def parse_rss_videos(xml_text: str) -> list[dict[str, Any]]:
    """Parse YouTube Atom XML feed into normalized social-scout items."""
    root = ET.fromstring(xml_text)
    channel_title = (root.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
    items: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        video_id = (entry.findtext("yt:videoId", default="", namespaces=ATOM_NS) or "").strip()
        title = (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        author = (entry.findtext("atom:author/atom:name", default=channel_title, namespaces=ATOM_NS) or "").strip()
        link_el = entry.find("atom:link", ATOM_NS)
        url = link_el.attrib.get("href") if link_el is not None else f"https://www.youtube.com/watch?v={video_id}"
        desc = (entry.findtext("media:group/media:description", default="", namespaces=ATOM_NS) or "").strip()
        views_el = entry.find("media:group/media:community/media:statistics", ATOM_NS)
        views = int(views_el.attrib["views"]) if (views_el is not None and "views" in views_el.attrib) else None
        pub_dt = common.parse_timestamp(published)
        items.append(
            {
                "id": video_id,
                "platform": "youtube",
                "title": title,
                "text": desc,
                "author": author,
                "channel": channel_title or author,
                "published_at": common.to_iso_utc(pub_dt) or published,
                "url": url,
                "duration_seconds": None,
                "is_short": "/shorts/" in (url or ""),
                "metrics": {"views": views} if views is not None else {},
            }
        )
    return items


def fetch_video_details_api(video_ids: list[str], api_key: str, cfg: dict[str, str]) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        params = urllib.parse.urlencode(
            {
                "part": "contentDetails,statistics,snippet",
                "id": ",".join(batch),
                "key": api_key,
            }
        )
        data = common.http_get_json(f"{YT_API_BASE}/videos?{params}", cfg=cfg)
        for v in data.get("items") or []:
            vid = v.get("id")
            if not vid:
                continue
            dur_s = parse_iso8601_duration_seconds((v.get("contentDetails") or {}).get("duration"))
            stats = v.get("statistics") or {}
            snippet = v.get("snippet") or {}
            details[vid] = {
                "duration_seconds": dur_s,
                "is_short": dur_s is not None and dur_s <= 61,
                "tags": snippet.get("tags") or [],
                "metrics": {
                    "views": int(stats["viewCount"]) if "viewCount" in stats else None,
                    "likes": int(stats["likeCount"]) if "likeCount" in stats else None,
                    "comments": int(stats["commentCount"]) if "commentCount" in stats else None,
                },
            }
    return details


def list_videos(
    target: str,
    since: str | None,
    until: str | None,
    content_type: str,
    limit: int,
    cfg: dict[str, str],
    dry_run: bool = False,
) -> dict[str, Any]:
    since_dt, until_dt = common.parse_time_window(since, until)
    if dry_run:
        api_key = bool(cfg.get("YOUTUBE_API_KEY", "").strip())
        return {
            "status": "dry_run",
            "platform": "youtube",
            "target": target,
            "mode": "data_api_v3" if api_key else "rss_fallback",
            "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
            "content_type": content_type,
            "limit": limit,
            "estimated_quota_units": (1 + (limit // 50 + 1) * 2) if api_key else 0,
        }

    channel_info = resolve_channel(target, cfg)
    api_key = cfg.get("YOUTUBE_API_KEY", "").strip()
    items: list[dict[str, Any]] = []

    if api_key and (channel_info.get("uploads_playlist_id") or channel_info.get("playlist_id")):
        playlist_id = channel_info.get("playlist_id") or channel_info["uploads_playlist_id"]
        next_page: str | None = None
        stop_paging = False

        while len(items) < limit and not stop_paging:
            params: dict[str, Any] = {
                "part": "snippet,contentDetails",
                "playlistId": playlist_id,
                "maxResults": min(50, limit - len(items)),
                "key": api_key,
            }
            if next_page:
                params["pageToken"] = next_page
            data = common.http_get_json(f"{YT_API_BASE}/playlistItems?{urllib.parse.urlencode(params)}", cfg=cfg)
            page_items = data.get("items") or []
            if not page_items:
                break

            for entry in page_items:
                snippet = entry.get("snippet") or {}
                vid = (entry.get("contentDetails") or {}).get("videoId") or (snippet.get("resourceId") or {}).get("videoId")
                published_raw = (entry.get("contentDetails") or {}).get("videoPublishedAt") or snippet.get("publishedAt")
                pub_dt = common.parse_timestamp(published_raw)

                # Uploads playlist is reverse-chronological, so we can stop once older than since_dt.
                if since_dt is not None and pub_dt is not None and pub_dt < since_dt:
                    stop_paging = True
                    break
                if not common.in_time_window(pub_dt, since_dt, until_dt):
                    continue

                items.append(
                    {
                        "id": vid,
                        "platform": "youtube",
                        "title": snippet.get("title") or "",
                        "text": snippet.get("description") or "",
                        "author": snippet.get("channelTitle") or channel_info.get("title"),
                        "channel": channel_info.get("title"),
                        "published_at": common.to_iso_utc(pub_dt) or published_raw,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "duration_seconds": None,
                        "is_short": False,
                        "tags": [],
                        "metrics": {},
                    }
                )
            next_page = data.get("nextPageToken")
            if not next_page:
                break

        # Enrich durations, Shorts flag, tags, and stats in 1 unit per 50 videos
        if items:
            details = fetch_video_details_api([it["id"] for it in items if it.get("id")], api_key, cfg)
            for it in items:
                extra = details.get(it["id"])
                if extra:
                    it.update(extra)
    else:
        # Zero-key Atom RSS fallback (latest ~15 videos)
        if channel_info.get("playlist_id"):
            rss_url = f"https://www.youtube.com/feeds/videos.xml?playlist_id={channel_info['playlist_id']}"
        else:
            rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_info['channel_id']}"
        _, xml_text, _ = common.http_get_text(rss_url, cfg=cfg)
        for it in parse_rss_videos(xml_text):
            pub_dt = common.parse_timestamp(it.get("published_at"))
            if common.in_time_window(pub_dt, since_dt, until_dt):
                items.append(it)
        items = items[:limit]

    # Filter content type (videos vs shorts vs all)
    if content_type == "videos":
        items = [it for it in items if not it.get("is_short")]
    elif content_type == "shorts":
        items = [it for it in items if it.get("is_short")]

    return {
        "status": "ok",
        "platform": "youtube",
        "mode": channel_info.get("mode"),
        "target": channel_info,
        "timeline": {"since": common.to_iso_utc(since_dt), "until": common.to_iso_utc(until_dt)},
        "content_type": content_type,
        "count": len(items),
        "items": items,
    }


def _transcript_via_library(video_id: str, lang: str) -> list[dict[str, Any]] | None:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    except ImportError:
        return None
    try:
        if hasattr(YouTubeTranscriptApi, "fetch"):
            api = YouTubeTranscriptApi()
            fetched = api.fetch(video_id, languages=[lang, "en"])
            return [{"start": round(s.start, 1), "text": s.text} for s in fetched]
        rows = YouTubeTranscriptApi.get_transcript(video_id, languages=[lang, "en"])
        return [{"start": round(float(r.get("start", 0)), 1), "text": r.get("text", "")} for r in rows]
    except Exception:
        return None


def _transcript_via_yt_dlp(video_id: str, lang: str) -> list[dict[str, Any]] | None:
    if not shutil.which("yt-dlp"):
        return None
    with tempfile.TemporaryDirectory() as tmpdir:
        out_tmpl = str(Path(tmpdir) / "%(id)s.%(ext)s")
        cmd = [
            "yt-dlp",
            "--skip-download",
            "--write-sub",
            "--write-auto-sub",
            "--sub-lang",
            f"{lang},en",
            "--sub-format",
            "json3",
            "-o",
            out_tmpl,
            f"https://www.youtube.com/watch?v={video_id}",
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except Exception:
            return None
        json_files = list(Path(tmpdir).glob("*.json3"))
        if not json_files:
            return None
        data = json.loads(json_files[0].read_text(encoding="utf-8"))
        segments: list[dict[str, Any]] = []
        for ev in data.get("events") or []:
            segs = ev.get("segs") or []
            text = "".join(s.get("utf8", "") for s in segs).strip()
            if text:
                segments.append({"start": round((ev.get("tStartMs") or 0) / 1000.0, 1), "text": text})
        return segments or None


def _transcript_via_stdlib(video_id: str, lang: str, cfg: dict[str, str]) -> list[dict[str, Any]] | None:
    """Best-effort pure-stdlib fallback: locate captionTracks baseUrl on watch page."""
    try:
        _, page, _ = common.http_get_text(f"https://www.youtube.com/watch?v={video_id}", cfg=cfg)
        m = re.search(r'"captionTracks"\s*:\s*(\[.*?\])', page)
        if not m:
            return None
        tracks = json.loads(m.group(1))
        chosen = None
        for preferred in (lang, "en"):
            for tr in tracks:
                if (tr.get("languageCode") or "").startswith(preferred):
                    chosen = tr
                    break
            if chosen:
                break
        if not chosen and tracks:
            chosen = tracks[0]
        if not chosen or not chosen.get("baseUrl"):
            return None
        _, xml_body, _ = common.http_get_text(chosen["baseUrl"], cfg=cfg)
        root = ET.fromstring(xml_body)
        segments: list[dict[str, Any]] = []
        for node in root.findall("text"):
            txt = html.unescape("".join(node.itertext())).replace("\n", " ").strip()
            if txt:
                segments.append({"start": round(float(node.attrib.get("start", "0")), 1), "text": txt})
        return segments or None
    except Exception:
        return None


def fetch_transcript(video_id: str, lang: str, cfg: dict[str, str], cache: common.LocalCache) -> dict[str, Any]:
    cache_key = common.LocalCache.make_key("yt_transcript", f"{video_id}:{lang}")
    cached = cache.get(cache_key)
    if cached is not None:
        cached["cached"] = True
        return cached

    backend = None
    segments = _transcript_via_library(video_id, lang)
    if segments:
        backend = "youtube_transcript_api"
    else:
        segments = _transcript_via_yt_dlp(video_id, lang)
        if segments:
            backend = "yt_dlp"
        else:
            segments = _transcript_via_stdlib(video_id, lang, cfg)
            if segments:
                backend = "stdlib_timedtext"

    if not segments:
        return {
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "available": False,
            "backend": None,
            "error": "No public captions/transcript available (or rate-limited). Install youtube-transcript-api or yt-dlp for better coverage.",
            "text": "",
        }

    full_text = " ".join(s["text"] for s in segments)
    result = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "available": True,
        "backend": backend,
        "segment_count": len(segments),
        "char_count": len(full_text),
        "text": full_text,
        "segments": segments[:400],
        "cached": False,
    }
    cache.set(cache_key, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube connector for social-scout.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve", help="Resolve a YouTube channel URL, @handle, or ID.")
    p_res.add_argument("--target", required=True)
    p_res.add_argument("--output", default=None)

    p_list = sub.add_parser("list-videos", help="List videos in a channel/playlist within a time window.")
    p_list.add_argument("--target", required=True)
    p_list.add_argument("--since", default="1 month", help="Relative window ('1 month', '30d') or YYYY-MM-DD.")
    p_list.add_argument("--until", default=None, help="Optional upper bound date/timestamp.")
    p_list.add_argument("--content-type", choices=("all", "videos", "shorts"), default="all")
    p_list.add_argument("--limit", type=int, default=100)
    p_list.add_argument("--dry-run", action="store_true")
    p_list.add_argument("--output", default=None)

    p_tr = sub.add_parser("transcripts", help="Fetch transcripts for one or more comma-separated video IDs.")
    p_tr.add_argument("--video-ids", required=True, help="Comma-separated YouTube video IDs.")
    p_tr.add_argument("--lang", default="en")
    p_tr.add_argument("--max-chars", type=int, default=20000, help="Truncate transcript text per video for context safety.")
    p_tr.add_argument("--output", default=None)

    args = parser.parse_args()
    cfg = common.load_config()
    ttl = float(cfg.get("SOCIAL_SCOUT_CACHE_TTL_HOURS", "6") or "6")
    cache = common.LocalCache(ttl_hours=ttl)

    try:
        if args.cmd == "resolve":
            common.emit_json({"status": "ok", "channel": resolve_channel(args.target, cfg)}, args.output)
        elif args.cmd == "list-videos":
            res = list_videos(
                args.target, args.since, args.until, args.content_type, args.limit, cfg, dry_run=args.dry_run
            )
            common.emit_json(res, args.output)
        elif args.cmd == "transcripts":
            vids = [v.strip() for v in args.video_ids.split(",") if v.strip()]
            results = []
            for vid in vids:
                tr = fetch_transcript(vid, args.lang, cfg, cache)
                if args.max_chars and len(tr.get("text", "")) > args.max_chars:
                    tr["text"] = tr["text"][: args.max_chars] + "... [truncated]"
                    tr["truncated"] = True
                results.append(tr)
            common.emit_json({"status": "ok", "platform": "youtube", "count": len(results), "transcripts": results}, args.output)
    except Exception as exc:
        common.fail(str(exc))


if __name__ == "__main__":
    main()
