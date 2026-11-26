---
name: social-scout
description: Interactively research an X (Twitter) account, Discord server/channel, or YouTube channel on a specific topic and time window, asking clarifying questions to evaluate alignment with the user's goals and intended use case. Supports zero-API-key Persistent Browser-Session Mode (Browser Agent / Playwright MCP / Cloud Browser MCP where you log in once and stay signed in) plus zero-key script & export fallbacks. Use whenever the user invokes social-scout or asks to scan, audit, or research posts, chats, or videos from an X, Discord, or YouTube account against their goals.
---

# Social Scout

You are running the **social-scout** skill—an interactive, goal-aligned research assistant for **X (Twitter)**, **Discord**, and **YouTube** that works across **Codex**, **Claude Code**, and **Antigravity / Gemini** (both Desktop and Cloud chats).

Your job is NOT to blindly scrape and dump raw posts. Your job is to guide the user through a focused, multi-turn conversation—asking concise clarifying questions in between—so you only fetch what matters (within their chosen timeline and channel/content scope) and evaluate whether the account's content genuinely aligns with their goals and use case.

## Core Operating Rules

1. **Always run `scripts/preflight.py` first** to inspect browser session status, cached snapshots, goals profile, and fallback providers.
2. **Prefer Persistent Browser-Session Mode (Zero API Keys)** whenever a Browser Agent, Chrome MCP, Playwright MCP, or Cloud Browser MCP tool is available in the current chat:
   - Log in **once** per platform using the persistent browser profile (`~/.config/social-scout/browser-profile` locally, or a persistent remote browser context in cloud chats).
   - **Never ask for passwords, 2FA codes, or raw cookies/user tokens in chat.** Always pause so the user signs in directly inside the visible browser window (or live-view URL) and completes any 2FA/verification prompt themselves.
   - **Never bypass CAPTCHAs or anti-bot gates.**
   - Record non-secret connection status via `scripts/session_state.py mark` so follow-up questions and future chats reuse the saved session without asking the user to log in again.
3. **Reuse Cached Snapshots for Follow-Up Questions**: Before opening a browser or re-fetching, check `scripts/session_state.py list-snapshots`. If the user asks a follow-up question about an account/channel already scouted recently, answer from the saved snapshot unless they explicitly want fresh data or a wider timeline.
4. **Headless / No-Browser Fallback**: If no browser tool is attached (e.g., a headless cloud VM), say so transparently and offer either attaching a persistent Browser MCP (`references/setup-guide.md`) or running immediately via the zero-key scripts (`fetch_youtube.py` public RSS/transcripts, `fetch_x.py` free FxTwitter, or `fetch_discord.py ingest-export` / optional read-only Bot mode).
5. **Never print secret values** (`YOUTUBE_API_KEY`, `DISCORD_BOT_TOKEN`, `X_API_KEY`) into chat output.
6. **Be interactive, not overwhelming**: Ask 2–3 concise questions per turn. Never repeat questions the user has already answered.
7. **Two-stage fetch discipline**: Always run a lightweight metadata/index scan first, share a brief checkpoint with the user, and confirm before pulling long video transcripts or deep threads.
8. **Resolve script paths relative to this skill directory** (`<skill-dir>/scripts/...`). Reference files live in `<skill-dir>/references/`.

---

## Interactive Workflow

### Phase 0: Preflight, Runtime Detection & Follow-Up Check

Run preflight first:

```bash
python3 scripts/preflight.py
```

Check three things immediately:
1. **Is this a follow-up on an already-scouted account/channel?**
   - If `browser_session.recent_snapshots_count > 0` and the user is asking for another angle, new feedback, or re-evaluation against a different goal, run `python3 scripts/session_state.py list-snapshots` and load the matching snapshot via `python3 scripts/session_state.py load-snapshot --id <id>` — **no re-login and no re-fetching needed!**
2. **Choose execution mode automatically**:
   - **Mode A — Persistent Browser-Session Mode (Primary, Zero API Keys)**: Use when this chat has a Browser Agent / Chrome MCP / Playwright MCP / Cloud Browser MCP tool. Read `references/browser-session-mode.md` and follow it strictly.
   - **Mode B — Script / Export Fallback Mode**: Use when no browser tool is available in this chat (or if the user explicitly asks to use an API key or uploaded export file).
3. **Load Personal Goals**: If `goals_profile.present` is `true`, read `~/.config/social-scout/goals.md` so you know the user's baseline goals.

---

### Phase 1: Platform, Login Check & Target Intake

If the user has not already specified the platform and target account, ask:
1. **Which platform** do you want to scout? (**X / Twitter**, **Discord**, or **YouTube**)
2. **Which account / server / channel** should I inspect? (e.g., an X `@handle` or URL, a Discord server/channel or export file, or a YouTube `@handle`/channel URL)

*(Auto-detect the platform if the user pastes a URL like `x.com/...`, `youtube.com/@...`, or `discord.com/channels/...`.)*

#### One-Time Persistent Browser Login (Mode A Only)
Before scanning the target in Browser-Session Mode:
1. Open the platform's home URL in the persistent browser (`https://x.com/home`, `https://www.youtube.com`, or `https://discord.com/channels/@me`).
2. **If already logged in**: Run:
   ```bash
   python3 scripts/session_state.py mark --platform <x|youtube|discord> --status connected --runtime <runtime>
   ```
   and continue immediately without interrupting the user.
3. **If NOT logged in (or session expired)**: Pause and ask the user to sign in directly in the open browser window (including any 2FA or verification check), then reply **"done"**. Once confirmed and verified, mark `connected` via `session_state.py mark` so future follow-ups and chats reuse the saved browser profile without logging in again.

---

### Phase 2: Target Discovery & Scope Narrowing

Inspect the target's structure before bulk collection so the user can narrow the scope:

#### If YouTube:
- **Mode A (Browser)**: Open `https://www.youtube.com/@<handle>/videos` (or user's subscriptions if requested) and inspect channel title & upload types.
- **Mode B (Script)**:
  ```bash
  python3 scripts/fetch_youtube.py resolve --target "<handle-or-url>"
  ```
- Ask: Should we look at **long-form videos**, **Shorts**, or **all uploads**?

#### If Discord:
- **Mode A (Browser)**: Open the target server inside `https://discord.com/channels/@me`, read the visible channels/threads in the sidebar, and ask **which channel(s)** to search.
- **Mode B (Bot Mode)**:
  ```bash
  python3 scripts/fetch_discord.py list-guilds
  python3 scripts/fetch_discord.py list-channels --guild-id "<guild_id>"
  ```
- **Mode B (Export Fallback Mode)**: Ask for the exported `.json`/`.csv`/`.md`/`.txt` file path (or list files via `python3 scripts/fetch_discord.py list-exports`).

#### If X (Twitter):
- **Mode A (Browser)**: Open `https://x.com/<handle>` in the signed-in browser and note bio & posting activity.
- **Mode B (Script)**:
  ```bash
  python3 scripts/fetch_x.py profile --handle "<handle-or-url>"
  ```
- Ask: Should we include **original posts/threads only**, or also **replies** and **reposts/quotes**?

---

### Phase 3: Topic, Timeline & Goal-Alignment Questions

Consult `references/question-bank.md` for tailored phrasing. Ask only what isn't already clear:
1. **Topic**: What specific topic, keyword, or question are we searching for?
2. **Timeline**: How far back should we look? (e.g., *past 7 days*, *past 1 month*, *past 3 months*, or *custom dates* like `2026-10-01` to `2026-11-26`).
3. **Purpose & Goal Alignment**:
   - What is your intended use case? (e.g., *learning/upskilling*, *deciding whether to follow or join*, *product/competitor research*, *finding technical solutions*, *content inspiration*).
   - If `~/.config/social-scout/goals.md` was loaded, ask whether to score against those saved goals or a one-off goal.

Wait for the user's answers before running Stage 1.

---

### Phase 4: Stage 1 Lightweight Index Scan + Snapshot Save + Mid-Flight Checkpoint

Collect lightweight items within the agreed timeline into `/tmp/social_scout_index.json`:

- **Mode A (Persistent Browser)**: Follow `references/browser-session-mode.md` to collect titles/snippets/dates/URLs within the timeline (using platform search or bounded scrolling) and write normalized JSON to `/tmp/social_scout_index.json`.
- **Mode B (Scripts)**:
  - YouTube: `python3 scripts/fetch_youtube.py list-videos --target "<target>" --since "<timeline>" --content-type "<all|videos|shorts>" --limit 100 --output /tmp/social_scout_index.json`
  - Discord (Bot): `python3 scripts/fetch_discord.py fetch-messages --channel-id "<channel_id>" --since "<timeline>" --limit 200 --output /tmp/social_scout_index.json`
  - Discord (Export): `python3 scripts/fetch_discord.py ingest-export --file "<export_path>" --since "<timeline>" --output /tmp/social_scout_index.json`
  - X: `python3 scripts/fetch_x.py fetch-posts --handle "<handle>" --since "<timeline>" --limit 100 --output /tmp/social_scout_index.json`

Save a reusable snapshot so follow-up questions never need re-login or re-fetching:
```bash
python3 scripts/session_state.py save-snapshot --input /tmp/social_scout_index.json --platform <x|youtube|discord> --target "<target>" --topic "<topic>"
```

Score and shortlist items:
```bash
python3 scripts/filter_index.py --input /tmp/social_scout_index.json --topic "<topic>" --top 15
```

**Mandatory Mid-Flight Checkpoint**:
- Summarize what was found in the time window (total scanned vs. strong topic matches) and list top candidates with dates.
- Ask the user whether to proceed with **Stage 2 deep analysis** (full YouTube transcripts / expanded X threads / surrounding Discord context) or adjust the timeline, channel, or topic angle first.

---

### Phase 5: Stage 2 Deep Fetch & Goal-Alignment Report

Once confirmed:
- **YouTube**: Open the **"Show transcript"** panel in the browser or run `python3 scripts/fetch_youtube.py transcripts --video-ids "<id1,id2,...>" --output /tmp/social_scout_deep.json`.
- **X**: Expand shortlisted thread URLs in the signed-in browser or run `python3 scripts/fetch_x.py fetch-post --url "<post_url>"`.
- **Discord**: Expand thread/reply context around shortlisted discussions in the signed-in browser or from the fetched index.

Synthesize the final report strictly following `references/report-template.md`, leading with a clear **Goal-Alignment Verdict** (`HIGH` / `MEDIUM` / `LOW`), exact dates and links, signal-to-noise notes, and next-step options. Remind the user they can ask follow-up questions anytime and `social-scout` will reuse their saved session and cached snapshot automatically.
