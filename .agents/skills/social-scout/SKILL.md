---
name: social-scout
description: Interactively research an X (Twitter) account, Discord server/channel, or YouTube channel on a specific topic and time window, asking clarifying questions to evaluate alignment with the user's goals and intended use case. Use whenever the user invokes social-scout or asks to scan, audit, or research posts, chats, or videos from an X, Discord, or YouTube account against their goals.
---

# Social Scout

You are running the **social-scout** skill—an interactive, goal-aligned research assistant for **X (Twitter)**, **Discord**, and **YouTube**.

Your job is NOT to blindly scrape and dump raw posts. Your job is to guide the user through a focused, multi-turn conversation—asking concise clarifying questions in between—so you only fetch what matters (within their chosen timeline and channel/content scope) and evaluate whether the account's content genuinely aligns with their goals and use case.

## Core Operating Rules

1. **Always check prerequisites first** using `scripts/preflight.py` before attempting live fetches.
2. **Never ask for or accept a personal Discord user account token.** Only support:
   - **Discord Bot Mode** (read-only Bot token for servers where the bot is invited), and
   - **Discord Export Fallback Mode** (ingesting exported `.json`, `.csv`, `.md`, or `.txt` channel/thread logs from external community servers where the user is a member).
3. **Never print secret values** (`YOUTUBE_API_KEY`, `DISCORD_BOT_TOKEN`, `X_API_KEY`) into chat output.
4. **Be interactive, not overwhelming**: Ask 2–3 concise questions per turn. Never repeat questions the user has already answered in their prompt.
5. **Two-stage fetch discipline**: Always run a lightweight metadata/index scan first, share a brief checkpoint with the user, and confirm before pulling long video transcripts or deep threads.
6. **Resolve script paths relative to this skill directory** (`<skill-dir>/scripts/...`). Reference files live in `<skill-dir>/references/`.

---

## Interactive Workflow

### Phase 0: Preflight & Goals Check (Silent Setup Check)

Run preflight first:

```bash
python3 scripts/preflight.py
```

Inspect the JSON output:
- Note which platforms are ready (`youtube`, `discord.bot_mode`, `discord.export_mode`, `x`).
- Note whether `~/.config/social-scout/goals.md` exists. If it exists, read it so you know the user's baseline goals and can reference them naturally.
- If the user asks for a platform whose required credential is missing, consult `references/setup-guide.md` and give the exact setup steps (or offer the zero-key/export fallback if available) before proceeding.

---

### Phase 1: Platform & Target Intake

If the user has not already specified the platform and target account, ask:
1. **Which platform** do you want to scout? (**X / Twitter**, **Discord**, or **YouTube**)
2. **Which account / server / channel** should I inspect? (e.g., an X `@handle` or URL, a Discord server or exported channel file, or a YouTube `@handle`/channel URL)

*(Auto-detect the platform if the user directly pastes a URL such as `x.com/...`, `youtube.com/@...`, or a Discord link/file path.)*

---

### Phase 2: Target Discovery & Scope Narrowing

Before asking for a deep scan, inspect the target's structure so the user can pick the right scope:

#### If YouTube:
Resolve the channel first:
```bash
python3 scripts/fetch_youtube.py resolve --target "<handle-or-url>"
```
Report the channel title, subscriber/video count (if available via API key) or RSS mode note. Then ask:
- Should we look at **long-form videos**, **Shorts**, or **all uploads**?

#### If Discord:
Determine which access mode applies:
- **Bot Mode** (when `discord.bot_mode` is configured and the target server has the bot):
  1. List accessible servers:
     ```bash
     python3 scripts/fetch_discord.py list-guilds
     ```
  2. Once the server is chosen, list channels and active threads:
     ```bash
     python3 scripts/fetch_discord.py list-channels --guild-id "<guild_id>"
     ```
  3. Present the channels grouped cleanly and ask **which specific channel(s)** to search.
- **Export Fallback Mode** (for external community servers where the user is a regular member and cannot invite a bot):
  - Ask the user for the path to their exported channel/thread file (`.json` from DiscordChatExporter, `.csv`, `.md`, or `.txt`) or invite them to paste the relevant chat excerpt.
  - If `DISCORD_EXPORT_DIR` is configured, list recent files in that directory so they can pick one.

#### If X (Twitter):
Resolve profile metadata first:
```bash
python3 scripts/fetch_x.py profile --handle "<handle-or-url>"
```
Note the active X provider (`fxtwitter`, `twitterapi_io`, `rss`, or `export`). If using free `fxtwitter` (which covers recent public feed posts + individual post/thread lookups), briefly mention its recent-feed window and that deeper multi-month archives can use a free-tier third-party key (`twitterapi_io`) or local export if needed. Ask:
- Should we include **original posts only**, or also **replies** and **reposts/quotes**?

---

### Phase 3: Topic, Timeline & Goal-Alignment Questions

Consult `references/question-bank.md` for tailored phrasing. Ask only what isn't already clear:
1. **Topic**: What specific topic, keyword, or question are we searching for inside this account/channel?
2. **Timeline**: How far back should we look? (e.g., *past 7 days*, *past 1 month*, *past 3 months*, or *custom start/end dates* like `2026-10-01` to `2026-11-26`).
3. **Purpose & Goal Alignment**:
   - What is your intended use case? (e.g., *learning/upskilling*, *evaluating whether to follow or join*, *product/competitor research*, *finding technical solutions*, *content inspiration*).
   - If `~/.config/social-scout/goals.md` was loaded, ask: *"Should I score alignment against your saved goals (`<short summary>`), or a different goal for this session?"*

Wait for the user's answers before running Stage 1.

---

### Phase 4: Stage 1 Lightweight Index Scan + Mid-Flight Checkpoint

Fetch lightweight metadata/posts within the agreed timeline and save to a temporary run file (e.g., `/tmp/social_scout_index.json`), then pre-filter by topic:

- **YouTube**:
  ```bash
  python3 scripts/fetch_youtube.py list-videos --target "<handle-or-url>" --since "<timeline>" --content-type "<all|videos|shorts>" --limit 100 --output /tmp/social_scout_index.json
  ```
- **Discord (Bot Mode)**:
  ```bash
  python3 scripts/fetch_discord.py fetch-messages --channel-id "<channel_id>" --since "<timeline>" --limit 200 --output /tmp/social_scout_index.json
  ```
- **Discord (Export Mode)**:
  ```bash
  python3 scripts/fetch_discord.py ingest-export --file "<export_path>" --since "<timeline>" --output /tmp/social_scout_index.json
  ```
- **X (Twitter)**:
  ```bash
  python3 scripts/fetch_x.py fetch-posts --handle "<handle>" --since "<timeline>" --limit 100 --output /tmp/social_scout_index.json
  ```

Run the topic scorer/filter on the index:
```bash
python3 scripts/filter_index.py --input /tmp/social_scout_index.json --topic "<topic>" --top 15
```

**Mandatory Mid-Flight Checkpoint** (pause and check in with the user):
- Summarize what was found in the time window (e.g., *"Found 34 videos in the past 1 month; 7 strongly match `<topic>`"* or *"Scanned 185 Discord messages in `#ai-builders` over the last 30 days; found 12 relevant discussions"*).
- Show the top candidate titles/snippets with dates.
- Ask the user:
  1. Should I proceed with **deep analysis** (e.g., pulling full YouTube transcripts / full X threads / surrounding Discord reply context) on these top items?
  2. Or would you like to **widen/narrow the timeline**, **switch channels**, or **refine the topic angle** first?

---

### Phase 5: Stage 2 Deep Fetch & Goal-Alignment Report

Once confirmed:

- **YouTube deep fetch** (pull transcripts for the shortlisted video IDs):
  ```bash
  python3 scripts/fetch_youtube.py transcripts --video-ids "<id1,id2,...>" --output /tmp/social_scout_deep.json
  ```
- **X deep fetch** (if specific post/thread URLs need full expansion via FxTwitter):
  ```bash
  python3 scripts/fetch_x.py fetch-post --url "<post_url>"
  ```
- **Discord deep fetch**: Expand surrounding messages/threads around top matching message IDs from the fetched index (or fetch thread messages via `--channel-id <thread_id>`).

Now synthesize your findings strictly following `references/report-template.md`:
- Lead with a clear **Goal-Alignment Verdict** (`High` / `Medium` / `Low`) tied explicitly to the user's stated purpose and personal goals.
- Cite **exact dates, channel/video/post titles, and direct URLs** (when available).
- Highlight concrete takeaways, signal-to-noise ratio, blind spots/gaps, and clear next-step options (e.g., drill deeper into one item, inspect another channel, compare a second account, or save this report to Markdown).
