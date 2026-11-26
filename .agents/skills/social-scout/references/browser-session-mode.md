# Persistent Browser-Session Mode (Zero API Keys)

This playbook defines how `social-scout` works when a **Browser Agent** or **Browser MCP** (such as Antigravity Desktop's built-in Chrome browser agent, local `@playwright/mcp` with `--user-data-dir`, Claude's Chrome integration, or a remote persistent Cloud Browser MCP) is available.

The goal is **log in once, stay signed in across follow-ups and future chats**—with **zero API keys** and **zero password sharing in chat**.

---

## 1. Security & Trust Rules (Mandatory)

1. **Never ask the user for passwords, 2FA codes, or raw cookies/tokens in chat.**
2. **Never attempt to solve or bypass a CAPTCHA, anti-bot challenge, or login wall automatically.** Always pause and let the user complete login / 2FA / verification directly in the visible browser window (or cloud live-view URL).
3. **Persistence lives in the browser profile, not in Git or chat logs**:
   - Local Desktop / CLI: persistent Chrome/Playwright `--user-data-dir` at `~/.config/social-scout/browser-profile` (`chmod 700`).
   - Cloud Chat: a remote persistent Browser MCP profile (e.g., persistent context ID on a hosted browser MCP) or built-in persistent browser workspace.
   - `scripts/session_state.py` stores **only** non-secret metadata (`connected`, display handle, last-verified timestamp) plus cached research snapshots.

---

## 2. One-Time Login Check & Persistence Flow

Whenever the user asks to scout **X**, **YouTube**, or **Discord** in Browser-Session Mode:

1. **Check saved state first**:
   ```bash
   python3 scripts/session_state.py status
   ```
2. **Verify live session in the persistent browser** (open the platform entry URL):
   - **X (Twitter)**: `https://x.com/home`
   - **YouTube**: `https://www.youtube.com`
   - **Discord**: `https://discord.com/channels/@me`
3. **Branch on what the browser shows**:
   - **Already signed in** (home feed / channel list / user avatar visible):
     - Immediately record/refresh status without interrupting the user:
       ```bash
       python3 scripts/session_state.py mark --platform <x|youtube|discord> --status connected --runtime <browser-agent|playwright-mcp|cloud-browser-mcp>
       ```
     - Proceed straight to target navigation!
   - **Login page or session expired**:
     - Mark expired/not_connected if previously connected.
     - Pause and prompt the user clearly:
       > *"Your persistent browser window is open at `<platform URL>`. Please sign into your `<Platform>` account directly in the browser (including any 2FA or verification prompt). Your login will stay saved in the persistent browser profile so you won't need to log in again for future chats or follow-up questions. Reply **done** once you're signed in!"*
     - Wait for the user to reply.
     - Re-verify the page in the browser, then run:
       ```bash
       python3 scripts/session_state.py mark --platform <x|youtube|discord> --status connected --runtime <runtime>
       ```

---

## 3. Platform Collection Patterns (Inside the Logged-In Browser)

### X (Twitter)
- Navigate to `https://x.com/<handle>` (or search `https://x.com/search?q=from%3A<handle>%20<topic>&f=live` to jump directly to topic-matched posts without excessive scrolling!).
- Scroll incrementally until post timestamps pass the user's `--since` timeline cutoff (e.g., past 1 month) or reach the agreed cap (default ~100 posts).
- Respect the user's choice of **original posts only** vs. **replies** vs. **reposts**.
- Pause at the **Stage-1 checkpoint** with candidate summaries before clicking into long threads/articles for Stage 2.

### YouTube
- Navigate to `https://www.youtube.com/@<handle>/videos` (or `/shorts`, `/streams`, or `/playlists` depending on user scope; or `https://www.youtube.com/feed/subscriptions` if the user wants to browse their own subscriptions).
- Read video titles, relative/exact publish dates, durations, and view counts within the timeline.
- Pause at the **Stage-1 checkpoint** to confirm the shortlisted videos.
- For Stage 2 transcripts, either open the video's **"Show transcript"** panel in the browser OR run `python3 scripts/fetch_youtube.py transcripts --video-ids "<ids>"` (fast & cached!).

### Discord
- Inside `https://discord.com/channels/@me`, list the user's joined servers or open the requested server/channel directly.
- Read the sidebar channel list and ask the user **which channel(s)** or forum threads to inspect (Phase 2).
- Within the chosen channel, use Discord's built-in search bar (`in:<channel> <topic> after:<YYYY-MM-DD>`) or scroll back to the `--since` date cutoff.
- Pause at the **Stage-1 checkpoint** with matching threads/discussions before expanding deep replies.

---

## 4. Saving Snapshots for Follow-Up Questions (No Re-Login, No Re-Fetch)

After collecting items from the browser (or scripts), write a normalized JSON file (same `{platform, target, timeline, items: [...]}` schema) and save it as a snapshot:

```bash
python3 scripts/session_state.py save-snapshot \
  --input /tmp/social_scout_index.json \
  --platform <x|youtube|discord> \
  --target "<account-or-channel>" \
  --topic "<topic>"
```

When the user asks a **follow-up question** in the same chat or a later chat (e.g., *"what else did they say about pricing?"*, *"re-score that against my new goal"*, *"give me another angle on those posts"*):
1. Check `python3 scripts/session_state.py list-snapshots`.
2. If a recent snapshot already covers the requested account/channel & timeline, load it with `python3 scripts/session_state.py load-snapshot` and answer immediately—**no re-login and no redundant browsing!**
3. Only open the browser again if the user asks for fresh data, a wider timeline, a different channel, or deep expansion of a specific post/video.

---

## 5. Desktop vs. Cloud Chat Behavior

- **Desktop / Local IDE & CLI** (Antigravity Desktop, Claude Code, Codex CLI/Desktop):
  - Cookies persist automatically across sessions inside `~/.config/social-scout/browser-profile` via `--user-data-dir` (or Antigravity Desktop's Chrome profile).
- **Cloud Chats** (Codex Web, Claude.ai Web, Antigravity Cloud):
  - **If a persistent remote Browser MCP is connected** (e.g., a hosted remote browser MCP with persistent profile/context IDs and a live-view login URL): use the exact same one-time login flow above so sessions survive across cloud chats!
  - **If NO browser tool is attached in the cloud chat**: do NOT fail or pretend to open a browser. Immediately tell the user:
    1. No interactive browser MCP/agent is attached to this cloud chat yet, AND
    2. Offer either connecting a persistent Browser MCP (see `references/setup-guide.md`) OR running right away using the zero-key fallback (`fetch_youtube.py` public RSS/transcripts, `fetch_x.py` free FxTwitter, or `fetch_discord.py ingest-export` on an uploaded log).
