#!/usr/bin/env python3
"""Offline unit & CLI tests for social-scout (Python stdlib unittest)."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "social-scout" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import common
import fetch_discord
import fetch_x
import fetch_youtube
import filter_index
import preflight
import session_state


class TestCommonUtilities(unittest.TestCase):
    def test_parse_time_window_relative_and_iso(self) -> None:
        ref = dt.datetime(2026, 11, 26, 12, 0, 0, tzinfo=dt.timezone.utc)
        since_dt, until_dt = common.parse_time_window("past 1 month", None, now=ref)
        self.assertEqual(since_dt, ref - dt.timedelta(days=30))
        self.assertEqual(until_dt, ref)

        since_w, _ = common.parse_time_window("2 weeks", None, now=ref)
        self.assertEqual(since_w, ref - dt.timedelta(days=14))

        since_iso, until_iso = common.parse_time_window("2026-10-01", "2026-10-31", now=ref)
        self.assertEqual(since_iso, dt.datetime(2026, 10, 1, 0, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(until_iso, dt.datetime(2026, 10, 31, 23, 59, 59, tzinfo=dt.timezone.utc))

    def test_redact_secrets(self) -> None:
        cfg = {
            "YOUTUBE_API_KEY": "AIzaSecretKey123456",
            "DISCORD_BOT_TOKEN": "BotSuperSecretToken999",
            "X_API_KEY": "xkey_secret_abcdef",
        }
        msg = "Failed calling ?key=AIzaSecretKey123456 with BotSuperSecretToken999 and xkey_secret_abcdef"
        redacted = common.redact_secrets(msg, cfg)
        self.assertNotIn("AIzaSecretKey123456", redacted)
        self.assertNotIn("BotSuperSecretToken999", redacted)
        self.assertNotIn("xkey_secret_abcdef", redacted)
        self.assertEqual(redacted.count("[REDACTED]"), 3)

    def test_local_cache_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = common.LocalCache(db_path=Path(tmp) / "cache.sqlite3", ttl_hours=1.0)
            key = common.LocalCache.make_key("yt", "abc123")
            self.assertIsNone(cache.get(key))
            cache.set(key, {"text": "hello world"})
            self.assertEqual(cache.get(key), {"text": "hello world"})


class TestPreflight(unittest.TestCase):
    def test_preflight_never_leaks_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "YOUTUBE_API_KEY=AIzaDoNotLeak12345\n"
                "DISCORD_BOT_TOKEN=DiscordSecretDoNotLeak\n"
                "X_PROVIDER=fxtwitter\n",
                encoding="utf-8",
            )
            res = preflight.check_preflight(env_file)
            rendered = json.dumps(res)
            self.assertNotIn("AIzaDoNotLeak12345", rendered)
            self.assertNotIn("DiscordSecretDoNotLeak", rendered)
            self.assertEqual(res["platforms"]["youtube"]["mode"], "data_api_v3")
            self.assertTrue(res["platforms"]["discord"]["bot_mode"]["configured"])
            self.assertTrue(res["platforms"]["discord"]["export_mode"]["ready"])
            self.assertEqual(res["platforms"]["x"]["provider"], "fxtwitter")
            self.assertTrue(res["platforms"]["x"]["ready"])


class TestYouTubeConnector(unittest.TestCase):
    def test_parse_targets_and_durations(self) -> None:
        self.assertEqual(
            fetch_youtube.parse_youtube_target("https://www.youtube.com/@GoogleDevelopers"),
            {"kind": "handle", "value": "@GoogleDevelopers"},
        )
        self.assertEqual(
            fetch_youtube.parse_youtube_target("UC_x5XG1OV2P6uZZ5FSM9Ttw"),
            {"kind": "channel_id", "value": "UC_x5XG1OV2P6uZZ5FSM9Ttw"},
        )
        self.assertEqual(
            fetch_youtube.parse_youtube_target("https://www.youtube.com/playlist?list=PL12345"),
            {"kind": "playlist_id", "value": "PL12345"},
        )
        self.assertEqual(fetch_youtube.parse_iso8601_duration_seconds("PT1H2M30S"), 3750)
        self.assertEqual(fetch_youtube.parse_iso8601_duration_seconds("PT45S"), 45)

    def test_parse_rss_videos(self) -> None:
        sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
              xmlns:media="http://search.yahoo.com/mrss/"
              xmlns="http://www.w3.org/2005/Atom">
          <title>Builder Channel</title>
          <entry>
            <yt:videoId>vid123</yt:videoId>
            <title>Building Portable AI Agent Skills</title>
            <link rel="alternate" href="https://www.youtube.com/watch?v=vid123"/>
            <author><name>Builder Channel</name></author>
            <published>2026-11-20T15:00:00+00:00</published>
            <media:group>
              <media:description>Deep dive into SKILL.md workflows for Codex and Claude.</media:description>
              <media:community><media:statistics views="4200"/></media:community>
            </media:group>
          </entry>
        </feed>
        """
        items = fetch_youtube.parse_rss_videos(sample_xml)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "vid123")
        self.assertEqual(items[0]["metrics"]["views"], 4200)
        self.assertFalse(items[0]["is_short"])

    def test_youtube_dry_run(self) -> None:
        res = fetch_youtube.list_videos("@TestChannel", "1 month", None, "videos", 50, {}, dry_run=True)
        self.assertEqual(res["status"], "dry_run")
        self.assertEqual(res["mode"], "rss_fallback")
        self.assertEqual(res["estimated_quota_units"], 0)


class TestDiscordConnector(unittest.TestCase):
    def test_snowflake_conversion_roundtrip(self) -> None:
        ts = dt.datetime(2026, 11, 15, 10, 30, 0, tzinfo=dt.timezone.utc)
        sf = fetch_discord.datetime_to_snowflake(ts)
        roundtrip = fetch_discord.snowflake_to_datetime(sf)
        self.assertEqual(int(roundtrip.timestamp()), int(ts.timestamp()))

    def test_ingest_discord_chat_exporter_json_and_timeline(self) -> None:
        sample = {
            "guild": {"id": "111", "name": "AI Builders"},
            "channel": {"id": "222", "name": "agent-workflows"},
            "messages": [
                {
                    "id": "1001",
                    "timestamp": "2026-11-20T18:00:00+00:00",
                    "content": "Here is our new SKILL.md pattern for Codex and Claude Code.",
                    "author": {"nickname": "Mitali"},
                    "reactions": [{"count": 4}],
                },
                {
                    "id": "1002",
                    "timestamp": "2026-08-01T10:00:00+00:00",
                    "content": "Old message outside the 1-month timeline.",
                    "author": {"nickname": "Alex"},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "agent-workflows.json"
            p.write_text(json.dumps(sample), encoding="utf-8")
            res = fetch_discord.ingest_export(p, since="2026-11-01", until="2026-11-26", channel_override=None, limit=50)
            self.assertEqual(res["mode"], "export_fallback")
            self.assertEqual(res["total_in_file"], 2)
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["items"][0]["id"], "1001")
            self.assertEqual(res["items"][0]["channel"], "#agent-workflows")
            self.assertEqual(res["items"][0]["metrics"]["reactions"], 4)

    def test_ingest_discord_plain_text_export(self) -> None:
        sample_txt = (
            "[2026-11-22 14:10] sam: Anyone tried running local LLM agents with YouTube transcripts?\n"
            "[2026-11-22 14:15] priya: Yes! Filtering titles first saves huge context tokens.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "general.txt"
            p.write_text(sample_txt, encoding="utf-8")
            res = fetch_discord.ingest_export(p, since="2026-11-01", until="2026-11-26", channel_override="general", limit=50)
            self.assertEqual(res["count"], 2)
            self.assertEqual(res["items"][0]["channel"], "#general")

    def test_bot_mode_fetch_messages_with_mocked_api(self) -> None:
        mock_channel = {"id": "222", "name": "dev-chat", "guild_id": "111"}
        mock_messages = [
            {
                "id": "5002",
                "timestamp": "2026-11-24T12:00:00+00:00",
                "content": "We deployed the new MCP workflow today.",
                "author": {"username": "dev1"},
                "reactions": [{"count": 2}],
            },
            {
                "id": "5001",
                "timestamp": "2026-09-01T12:00:00+00:00",
                "content": "Too old message.",
                "author": {"username": "dev2"},
            },
        ]

        def fake_get_json(url: str, headers=None, cfg=None):
            if url.endswith("/channels/222"):
                return mock_channel
            return mock_messages

        with mock.patch.object(common, "http_get_json", side_effect=fake_get_json):
            res = fetch_discord.fetch_messages_bot(
                channel_id="222",
                since="2026-11-01",
                until="2026-11-26",
                limit=50,
                cfg={"DISCORD_BOT_TOKEN": "fake-bot-token"},
            )
        self.assertEqual(res["mode"], "bot")
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["items"][0]["channel"], "#dev-chat")
        self.assertEqual(res["items"][0]["url"], "https://discord.com/channels/111/222/5002")


class TestXConnector(unittest.TestCase):
    def test_normalize_handle_and_post_url(self) -> None:
        self.assertEqual(fetch_x.normalize_handle("https://x.com/OpenAIDevs"), "OpenAIDevs")
        self.assertEqual(fetch_x.normalize_handle("@GoogleDeepMind"), "GoogleDeepMind")
        self.assertEqual(
            fetch_x.parse_post_url("https://x.com/alice/status/1899999999"),
            ("alice", "1899999999"),
        )

    def test_parse_fxtwitter_rss_and_filters(self) -> None:
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>@alice</title>
            <item>
              <title>Shipping portable agent skills</title>
              <description>Just shipped a SKILL.md workflow that runs on Codex, Claude Code, and Gemini.</description>
              <link>https://fxtwitter.com/alice/status/101</link>
              <pubDate>Thu, 20 Nov 2026 16:00:00 +0000</pubDate>
            </item>
            <item>
              <title>RT by @alice: Some retweet</title>
              <description>RT @bob: Cool demo!</description>
              <link>https://fxtwitter.com/alice/status/102</link>
              <pubDate>Thu, 21 Nov 2026 16:00:00 +0000</pubDate>
            </item>
          </channel>
        </rss>
        """
        with mock.patch.object(common, "http_get_text", return_value=(200, rss_xml, {})):
            res = fetch_x.fetch_posts(
                handle="@alice",
                provider="fxtwitter",
                since="2026-11-01",
                until="2026-11-26",
                include_replies=False,
                include_reposts=False,
                limit=50,
                cfg={},
            )
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["items"][0]["id"], "101")
        self.assertEqual(res["items"][0]["url"], "https://x.com/alice/status/101")

    def test_ingest_x_archive_js_export(self) -> None:
        archive_js = (
            'window.YTD.tweets.part0 = [{"tweet": {"id_str": "777", '
            '"created_at": "Wed Nov 18 21:40:00 +0000 2026", '
            '"full_text": "Agent skill design checklist for coding chats", '
            '"favorite_count": "12", "retweet_count": "3"}}];'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tweets.js"
            p.write_text(archive_js, encoding="utf-8")
            res = fetch_x.fetch_posts(
                handle="@alice",
                provider="export",
                since="2026-11-01",
                until="2026-11-26",
                include_replies=True,
                include_reposts=True,
                limit=20,
                cfg={},
                export_file=p,
            )
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["items"][0]["id"], "777")
        self.assertEqual(res["items"][0]["metrics"]["likes"], 12)


class TestFilterIndex(unittest.TestCase):
    def test_topic_scoring_and_ranking(self) -> None:
        payload = {
            "platform": "youtube",
            "target": {"title": "AI Engineering"},
            "items": [
                {
                    "id": "v1",
                    "title": "Unrelated Cooking Vlog",
                    "text": "Making pasta from scratch.",
                    "published_at": "2026-11-25T10:00:00Z",
                    "url": "https://youtube.com/watch?v=v1",
                },
                {
                    "id": "v2",
                    "title": "AI Agent Workflows with SKILL.md",
                    "text": "Step-by-step guide to building agent workflows across Codex and Claude.",
                    "published_at": "2026-11-20T10:00:00Z",
                    "url": "https://youtube.com/watch?v=v2",
                },
            ],
        }
        res = filter_index.filter_index(payload, topic="AI agent workflows", top_n=5)
        self.assertEqual(res["stats"]["total_scanned"], 2)
        self.assertEqual(res["stats"]["matching_items"], 1)
        self.assertEqual(res["shortlist"][0]["id"], "v2")
        self.assertGreater(res["shortlist"][0]["score"], 5.0)


class TestInstallerAndSkillFrontmatter(unittest.TestCase):
    def test_skill_frontmatter_valid(self) -> None:
        skill_md = (REPO_ROOT / ".agents" / "skills" / "social-scout" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertIn("name: social-scout\n", skill_md)
        self.assertIn("description:", skill_md)

    def test_install_script_dry_run_and_project_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                ["bash", str(REPO_ROOT / "install.sh"), "--project", tmp, "--copy"],
                check=True,
                capture_output=True,
                text=True,
                env={**os.environ, "XDG_CONFIG_HOME": tmp},
            )
            self.assertIn("Done!", proc.stdout)
            self.assertTrue((Path(tmp) / ".agents" / "skills" / "social-scout" / "SKILL.md").is_file())
            self.assertTrue((Path(tmp) / ".claude" / "skills" / "social-scout" / "SKILL.md").is_file())
            self.assertTrue((Path(tmp) / "social-scout" / ".env").is_file())
            self.assertTrue((Path(tmp) / "social-scout" / "goals.md").is_file())
            self.assertTrue((Path(tmp) / "social-scout" / "browser-profile").is_dir())
            mcp_json = (Path(tmp) / "social-scout" / "mcp-playwright.json").read_text(encoding="utf-8")
            self.assertIn(f"{tmp}/social-scout/browser-profile", mcp_json)
            codex_toml = (Path(tmp) / "social-scout" / "codex-playwright.toml").read_text(encoding="utf-8")
            self.assertIn(f"{tmp}/social-scout/browser-profile", codex_toml)


class TestBrowserSessionState(unittest.TestCase):
    def test_mark_platform_and_snapshot_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "session-state.json"
            snaps_dir = Path(tmp) / "snapshots"
            profile_dir = Path(tmp) / "browser-profile"

            with mock.patch.dict(os.environ, {"SOCIAL_SCOUT_BROWSER_PROFILE": str(profile_dir)}):
                updated = session_state.mark_platform(
                    platform="x",
                    status="connected",
                    account_label="@mitali",
                    runtime="playwright-mcp",
                    state_path=state_path,
                )
                self.assertEqual(updated["platforms"]["x"]["status"], "connected")
                self.assertEqual(updated["platforms"]["x"]["account_label"], "@mitali")
                self.assertIsNotNone(updated["platforms"]["x"]["last_verified_at"])
                self.assertTrue(profile_dir.is_dir())

                sample_index = Path(tmp) / "index.json"
                sample_index.write_text(
                    json.dumps({"platform": "x", "target": "@OpenAIDevs", "items": [{"id": "1", "text": "hello"}]}),
                    encoding="utf-8",
                )
                saved = session_state.save_snapshot(
                    input_file=sample_index,
                    platform="x",
                    target="@OpenAIDevs",
                    topic="Codex",
                    state_path=state_path,
                    snapshots_dir=snaps_dir,
                )
                self.assertEqual(saved["status"], "ok")
                listed = session_state.list_snapshots(snapshots_dir=snaps_dir)
                self.assertEqual(listed["count"], 1)
                loaded = session_state.load_snapshot(state_path=state_path, snapshots_dir=snaps_dir)
                self.assertEqual(loaded["topic"], "Codex")
                self.assertEqual(loaded["data"]["items"][0]["id"], "1")


if __name__ == "__main__":
    unittest.main()
