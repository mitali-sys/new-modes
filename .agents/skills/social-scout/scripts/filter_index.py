#!/usr/bin/env python3
"""Stage-1 topic relevance pre-filter and index summarizer for social-scout."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "into", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "using", "vs", "with", "about", "what", "when", "where", "why", "your",
}


def tokenize(text: str) -> list[str]:
    return [tok for tok in re.findall(r"[a-z0-9][a-z0-9_\-+#.]*", text.lower()) if len(tok) > 1]


def extract_topic_terms(topic: str, extra_keywords: list[str] | None = None) -> tuple[str, list[str]]:
    phrase = " ".join(topic.strip().lower().split())
    terms = [t for t in tokenize(phrase) if t not in STOPWORDS]
    if extra_keywords:
        for kw in extra_keywords:
            for t in tokenize(kw):
                if t not in STOPWORDS and t not in terms:
                    terms.append(t)
    # Deduplicate preserving order
    seen: set[str] = set()
    unique_terms: list[str] = []
    for t in terms:
        if t not in seen:
            seen.add(t)
            unique_terms.append(t)
    return phrase, unique_terms


def score_item(item: dict[str, Any], phrase: str, terms: list[str]) -> tuple[float, list[str]]:
    title = str(item.get("title") or "")
    text = str(item.get("text") or item.get("description") or "")
    tags = " ".join(str(t) for t in (item.get("tags") or []))
    channel = str(item.get("channel") or "")

    title_l = title.lower()
    body_l = f"{text} {tags} {channel}".lower()
    combined = f"{title_l} {body_l}"

    score = 0.0
    matched: list[str] = []

    if phrase and len(phrase) >= 3:
        if phrase in title_l:
            score += 6.0
            matched.append(f'phrase:"{phrase}"')
        elif phrase in body_l:
            score += 4.0
            matched.append(f'phrase:"{phrase}"')

    for term in terms:
        # Word-boundary-friendly match, falling back to substring for compound terms
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        title_hits = len(re.findall(pattern, title_l))
        body_hits = len(re.findall(pattern, body_l))
        if title_hits > 0 or body_hits > 0:
            matched.append(term)
            score += min(title_hits, 3) * 2.5 + min(body_hits, 5) * 1.0
        elif len(term) >= 5 and term in combined:
            matched.append(term)
            score += 0.6

    # Slight coverage boost when multiple distinct topic terms appear together
    distinct_term_matches = sum(1 for m in matched if not m.startswith('phrase:'))
    if len(terms) > 1 and distinct_term_matches > 1:
        score += 1.5 * (distinct_term_matches / len(terms))

    return round(score, 2), matched


def filter_index(
    payload: dict[str, Any],
    topic: str,
    extra_keywords: list[str] | None = None,
    top_n: int = 15,
    min_score: float = 0.5,
) -> dict[str, Any]:
    items = payload.get("items") or []
    phrase, terms = extract_topic_terms(topic, extra_keywords)

    scored: list[dict[str, Any]] = []
    channels = Counter()
    dates: list[str] = []

    for item in items:
        if item.get("channel"):
            channels[str(item["channel"])] += 1
        if item.get("published_at"):
            dates.append(str(item["published_at"])[:10])

        rel_score, matched = score_item(item, phrase, terms)
        if rel_score >= min_score:
            snippet_src = str(item.get("title") or item.get("text") or "").strip().replace("\n", " ")
            scored.append(
                {
                    "id": item.get("id"),
                    "published_at": item.get("published_at"),
                    "author": item.get("author"),
                    "channel": item.get("channel"),
                    "title": item.get("title"),
                    "snippet": snippet_src[:220],
                    "url": item.get("url"),
                    "score": rel_score,
                    "matched_terms": matched,
                    "metrics": item.get("metrics") or {},
                }
            )

    scored.sort(key=lambda x: (x["score"], x.get("published_at") or ""), reverse=True)
    shortlist = scored[:top_n]

    return {
        "status": "ok",
        "platform": payload.get("platform"),
        "target": payload.get("target"),
        "topic": topic,
        "topic_terms": terms,
        "timeline": payload.get("timeline"),
        "stats": {
            "total_scanned": len(items),
            "matching_items": len(scored),
            "shortlisted": len(shortlist),
            "earliest_item_date": min(dates) if dates else None,
            "latest_item_date": max(dates) if dates else None,
            "channels_seen": dict(channels.most_common(10)),
        },
        "shortlist": shortlist,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Score and shortlist Stage-1 social-scout items for a topic.")
    parser.add_argument("--input", required=True, help="Path to JSON output from fetch_youtube/fetch_discord/fetch_x.")
    parser.add_argument("--topic", required=True, help="Topic or query string to match against.")
    parser.add_argument("--keywords", default="", help="Optional comma-separated additional keywords.")
    parser.add_argument("--top", type=int, default=15, help="Maximum shortlist items to return (default: 15).")
    parser.add_argument("--min-score", type=float, default=0.5, help="Minimum relevance score threshold.")
    parser.add_argument("--output", default=None, help="Optional output JSON file path.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.is_file():
        common.fail(f"Input file not found: {in_path}")

    payload = json.loads(in_path.read_text(encoding="utf-8"))
    extra = [k.strip() for k in args.keywords.split(",") if k.strip()] if args.keywords else []
    result = filter_index(payload, args.topic, extra, top_n=args.top, min_score=args.min_score)
    common.emit_json(result, args.output)


if __name__ == "__main__":
    main()
