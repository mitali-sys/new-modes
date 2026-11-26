# social-scout

A portable personal **Agent Skill** (`SKILL.md` standard) for **OpenAI Codex**, **Claude Code**, and **Google Antigravity / Gemini CLI**.

Invoke `social-scout` in any chat to interactively research an **X (Twitter)** account, **Discord** server/channel, or **YouTube** channel on a specific topic and time window—complete with clarifying questions in between, a two-stage fetch checkpoint, and a link-backed **Goal-Alignment Report**.

---

## Features

- **Write once, run anywhere**: Standard `.agents/skills/social-scout/SKILL.md` package with a one-command `./install.sh` for Codex, Claude Code, and Antigravity/Gemini.
- **Interactive multi-turn workflow**:
  - Verifies connected accounts via `preflight.py`.
  - Asks for platform, account/channel scope, topic, timeline (e.g., *"past 1 month"*), and your intended goal/use case.
  - Runs a lightweight Stage-1 index scan and pauses for your confirmation before pulling full YouTube transcripts or deep threads.
- **Zero required pip dependencies**: Core scripts run on Python 3.10+ standard library alone (with optional `youtube-transcript-api` / `yt-dlp` boost for YouTube captions).
- **Platform connectors**:
  - **YouTube**: Quota-efficient free YouTube Data API v3 (`uploads` playlist traversal) + zero-key Atom RSS fallback + multi-backend transcript caching.
  - **Discord (Dual-Mode)**:
    - *Bot Mode* — Read-only Discord Bot REST API (list servers, channels, threads; Snowflake-paginated message history) for servers where you can invite your bot.
    - *Export Fallback Mode* — ToS-compliant local ingestion of `.json` (DiscordChatExporter), `.csv`, `.md`, or `.txt` channel/thread exports for external community servers where you are a regular member.
  - **X (Twitter) (Free-First)**:
    - *FxTwitter (`fxtwitter`)* — Default, 100% free, zero API key (profile lookup, recent public feed, single post/thread expansion).
    - *Third-Party Read API (`twitterapi_io`)* — Optional free starter-credit / low-cost paginated multi-month history & search.
    - *Custom RSS (`rss`)* & *Local Export (`export`)* — Works with self-hosted RSSHub, RSS.app free feeds, or X archive `tweets.js`.

---

## Quick Start

### 1. Install the Skill Globally (Codex + Claude Code + Antigravity/Gemini)

```bash
chmod +x install.sh
./install.sh
```

What `./install.sh` does:
- Symlinks `social-scout` into:
  - `~/.agents/skills/social-scout` (OpenAI Codex & Antigravity/Gemini)
  - `~/.gemini/skills/social-scout` (Antigravity / Gemini CLI)
  - `~/.claude/skills/social-scout` (Claude Code)
- Creates `~/.config/social-scout/.env` (`chmod 600`, outside Git) and `~/.config/social-scout/goals.md` from templates if they don't already exist.

> Prefer installing only for specific clients or into a single workspace?
> `./install.sh --clients codex,claude --project /path/to/workspace`

### 2. Connect Your Accounts & Set Your Goals

1. Edit `~/.config/social-scout/.env` (see [setup-guide.md](.agents/skills/social-scout/references/setup-guide.md) for step-by-step instructions for YouTube, Discord Bot/Export, and free X providers).
2. Edit `~/.config/social-scout/goals.md` with your ongoing goals and what "high-signal" content looks like for you.
3. Verify your setup:

```bash
python3 .agents/skills/social-scout/scripts/preflight.py
```

*(Optional — improves YouTube transcript coverage)*:
```bash
pip install youtube-transcript-api yt-dlp
```

---

## How to Use in Chat

Once installed, trigger `social-scout` in **Codex**, **Claude Code**, or **Antigravity / Gemini**:

- *"Use social-scout to check if this YouTube channel covers practical AI agent architectures over the past 2 months."*
- *"Run social-scout on my Discord server — I want to scan the past 1 month of discussions about deployment issues."*
- *"Use social-scout on this exported Discord channel log (`/path/to/ai-builders.json`) for the past 30 days on local LLMs."*
- *"Use social-scout to scan `@handle` on X for posts about developer tools and tell me if it aligns with my goals."*

The skill will guide you through channel/scope selection, clarifying goal questions, a Stage-1 shortlist checkpoint, and a final Goal-Alignment Report.

---

## Repository Layout

```text
new-modes/
├── README.md
├── install.sh
├── pyproject.toml
├── config/.env.example
├── .agents/skills/social-scout/
│   ├── SKILL.md
│   ├── references/
│   │   ├── goals-profile.example.md
│   │   ├── question-bank.md
│   │   ├── report-template.md
│   │   └── setup-guide.md
│   └── scripts/
│       ├── common.py
│       ├── preflight.py
│       ├── fetch_youtube.py
│       ├── fetch_discord.py
│       ├── fetch_x.py
│       └── filter_index.py
└── tests/
    └── test_social_scout.py
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
