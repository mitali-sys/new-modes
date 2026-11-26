# Social Scout Setup Guide (Zero-API-Key Browser Mode + Fallbacks)

All personal config, browser profiles, and optional keys live **outside Git** in `~/.config/social-scout/`.

---

## Primary Setup: Persistent Browser-Session Mode (Zero API Keys)

Log into **X**, **YouTube**, and **Discord** **once** inside a persistent browser profile—no API keys needed, and no repeated logins on follow-up questions or future chats.

### 1. Desktop / Local CLI (Antigravity Desktop, Claude Code, Codex CLI/Desktop)

#### Option A — Antigravity Desktop Built-in Browser Agent (Zero Extra Config)
1. Open this repository (or install globally via `./install.sh`) in **Antigravity Desktop IDE**.
2. Invoke `social-scout` in chat.
3. On your first run per platform, Antigravity opens `x.com`, `youtube.com`, or `discord.com`. Sign in directly in the visible browser window and reply **"done"**.
4. Your browser profile persists across chats automatically—no re-login required until the platform expires your session.

#### Option B — Shared Persistent Playwright MCP (Works Across Antigravity Desktop, Claude Code & Codex)
Run `./install.sh` once; it creates `~/.config/social-scout/browser-profile` (`chmod 700`) and generates ready-to-paste MCP configs with your exact home directory path:
- `~/.config/social-scout/mcp-playwright.json` -> paste into **Antigravity Desktop** MCP config or **Claude Code** (`~/.claude.json` / `.mcp.json`).
- `~/.config/social-scout/codex-playwright.toml` -> append to **Codex** (`~/.codex/config.toml`).

Because all three clients point `--user-data-dir` to the **same** `~/.config/social-scout/browser-profile`, logging into X, YouTube, and Discord once works across **Antigravity Desktop, Claude Code, and Codex**!

> [!NOTE]
> Only run one browser client against `~/.config/social-scout/browser-profile` at a time (Chrome locks a user-data-dir while a window is open).

### 2. Cloud Chats (Codex Web, Claude.ai Web, Antigravity Cloud)

Cloud chat VMs do not have a local desktop screen by default. You have two clean paths in cloud chats:
1. **Persistent Remote Browser MCP (Recommended for full login-once in Cloud)**:
   - Connect a hosted remote Browser MCP server that supports **persistent browser contexts/profiles** and a **live-view URL** (for example, Browserbase MCP, Steel Browser MCP, or a self-hosted Playwright MCP running on your own VPS/machine with `--user-data-dir`).
   - Open the remote browser's live-view once to log into X, YouTube, and Discord; every future cloud chat connected to that persistent context stays logged in!
2. **Zero-Key Headless Fallback (Works immediately in any Cloud VM without a browser)**:
   - **YouTube**: Works out of the box (latest ~15 videos via public RSS + transcript extraction).
   - **X (Twitter)**: Works out of the box via free `fxtwitter` mode.
   - **Discord**: Upload an exported `.json`/`.csv`/`.md`/`.txt` channel log directly into the cloud chat.

---

## Optional Fallback Setup: Script Connectors (For Headless / Automated Use)

Only needed if you run `social-scout` without a browser tool and want deeper headless timelines. Edit `~/.config/social-scout/.env` (`chmod 600`):

### YouTube (Free Data API v3 — 10,000 units/day)
1. Enable **YouTube Data API v3** in [Google Cloud Console](https://console.cloud.google.com/) and create an API key.
2. Add `YOUTUBE_API_KEY=...` to `~/.config/social-scout/.env`.
3. Optional transcript boost: `pip install youtube-transcript-api yt-dlp`.

### Discord (Dual-Mode Headless Fallback)
- **Bot Mode** (servers you own/admin or where admins invite your bot): Create a read-only Bot in the [Discord Developer Portal](https://discord.com/developers/applications) with `View Channels`, `Read Message History`, and `Message Content Intent`, then set `DISCORD_BOT_TOKEN=...`.
- **Export Fallback Mode** (external community servers): Save channel logs (`.json`, `.csv`, `.md`, `.txt`) and pass them to `fetch_discord.py ingest-export --file <path>` (or set `DISCORD_EXPORT_DIR`).
- *Never use a personal Discord user account token (violates Discord Terms of Service).*

### X / Twitter (Free-First Headless Fallbacks)
- `X_PROVIDER=fxtwitter` *(default, 100% free, zero key)*: Public profile + recent feed + single post expansion.
- `X_PROVIDER=twitterapi_io` *(optional free starter credits)*: Set `X_API_KEY=...` for paginated multi-month history.
- `X_PROVIDER=rss`: Set `X_RSS_URL_TEMPLATE=...` for self-hosted RSSHub or RSS.app free feeds.
- `X_PROVIDER=export`: Ingest local JSON / X archive `tweets.js` / text files.

---

## Verify Setup

```bash
python3 .agents/skills/social-scout/scripts/preflight.py
```
