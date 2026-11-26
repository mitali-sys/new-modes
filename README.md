# social-scout

A portable personal **Agent Skill** (`SKILL.md` standard) for **OpenAI Codex**, **Claude Code**, and **Google Antigravity / Gemini CLI**.

Invoke `social-scout` in any chat to interactively research an **X (Twitter)** account, **Discord** server/channel, or **YouTube** channel on a specific topic and time window—complete with clarifying questions in between, a two-stage fetch checkpoint, and a link-backed **Goal-Alignment Report**.

---

## Features

- **Zero-API-Key Persistent Browser-Session Mode (Primary)**:
  - Works with **Antigravity Desktop's Browser Agent**, **Playwright MCP** (`@playwright/mcp` with a persistent `--user-data-dir`), **Claude Chrome integration**, or a **Cloud Persistent Browser MCP**.
  - **Log in once, stay signed in**: Your browser cookies remain strictly inside `~/.config/social-scout/browser-profile` (`chmod 700`) — never in Git or chat logs — while `session_state.py` tracks connected status and saves research snapshots so follow-up questions reuse prior data without re-logging in or re-scraping.
- **Write once, run anywhere**: Standard `.agents/skills/social-scout/SKILL.md` package (plus `.claude/skills/social-scout` symlink) and a one-command `./install.sh` for Codex, Claude Code, and Antigravity/Gemini.
- **Interactive multi-turn workflow**:
  - Checks saved browser login state, cached snapshots, and goals profile via `preflight.py`.
  - Asks for platform, account/channel scope, topic, timeline (e.g., *"past 1 month"*), and your intended goal/use case.
  - Runs a lightweight Stage-1 index scan and pauses for your confirmation before pulling full YouTube transcripts or deep threads.
- **Headless / Zero-Key Script Fallbacks (Python 3.10+ stdlib only)**:
  - **YouTube**: Zero-key Atom RSS fallback + cached multi-backend transcript fetching (plus optional free YouTube Data API v3 for multi-month headless scans).
  - **Discord**: Dual-mode headless fallback — read-only **Bot Mode** *plus* ToS-compliant **Export Fallback Mode** (`.json`, `.csv`, `.md`, `.txt`).
  - **X (Twitter)**: Free-first zero-key `fxtwitter` default, plus optional `twitterapi_io`, custom `rss`, or local `export` (`tweets.js`).

---

## Quick Start (Zero API Keys)

### 1. Install the Skill Globally (Codex + Claude Code + Antigravity/Gemini)

```bash
git clone https://github.com/mitali-sys/new-modes.git
cd new-modes
./install.sh
```

What `./install.sh` does:
- Symlinks `social-scout` into `~/.agents/skills/social-scout`, `~/.gemini/skills/social-scout`, and `~/.claude/skills/social-scout`.
- Creates `~/.config/social-scout/browser-profile` (`chmod 700`) for persistent browser logins.
- Generates ready-to-paste persistent Playwright MCP configs with your resolved path:
  - `~/.config/social-scout/mcp-playwright.json` (for **Antigravity Desktop** & **Claude Code**)
  - `~/.config/social-scout/codex-playwright.toml` (for **Codex** `~/.codex/config.toml`)
- Initializes `~/.config/social-scout/goals.md` and `~/.config/social-scout/.env` (`chmod 600`, outside Git).

### 2. Enable Persistent Browser Session (Log In Once)

- **Antigravity Desktop IDE**: Works out of the box with its built-in Browser Agent, or paste `~/.config/social-scout/mcp-playwright.json` into your MCP config.
- **Claude Code**: Paste `~/.config/social-scout/mcp-playwright.json` into `~/.claude.json` (or `.mcp.json`).
- **Codex CLI / Desktop**: Append `~/.config/social-scout/codex-playwright.toml` to `~/.codex/config.toml`.
- **Cloud Chats (Antigravity Cloud / Codex Web / Claude Web)**: Connect a remote persistent Browser MCP (with persistent context + live-view login), **or** run immediately using the zero-key headless fallbacks (public YouTube RSS/transcripts, free X `fxtwitter`, or uploaded Discord exports). See [setup-guide.md](.agents/skills/social-scout/references/setup-guide.md).

### 3. Verify Your Setup

```bash
python3 .agents/skills/social-scout/scripts/preflight.py
```

---

## How to Use in Chat

Invoke `social-scout` in **Codex** (`$social-scout`), **Claude Code** (`/social-scout`), or **Antigravity / Gemini**:

- *"Use social-scout to scout a YouTube channel / X account / Discord server — ask me what you need to get started."*
- On your **first run per platform** in Browser-Session Mode, `social-scout` opens the platform login page and pauses so you can sign in directly in the browser window.
- On **every follow-up question or future chat**, `social-scout` reuses your saved persistent browser session and cached research snapshots automatically — no repeated logins!

---

## Repository Layout

```text
new-modes/
├── README.md
├── install.sh
├── pyproject.toml
├── config/
│   ├── .env.example
│   ├── mcp-playwright.json
│   └── codex-playwright.toml
├── .agents/skills/social-scout/
│   ├── SKILL.md
│   ├── references/
│   │   ├── browser-session-mode.md
│   │   ├── goals-profile.example.md
│   │   ├── question-bank.md
│   │   ├── report-template.md
│   │   └── setup-guide.md
│   └── scripts/
│       ├── common.py
│       ├── preflight.py
│       ├── session_state.py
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
