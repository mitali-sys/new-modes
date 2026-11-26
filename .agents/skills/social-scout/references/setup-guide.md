# Social Scout Account & Connector Setup Guide

All credentials live outside Git in `~/.config/social-scout/.env` (`chmod 600`).

---

## 1. YouTube Setup (Free)

- **Zero-Key Mode (works immediately)**: `fetch_youtube.py` falls back to YouTube's public Atom feed for the latest ~15 uploads of any channel.
- **Full Timeline Mode (Recommended — Free, 10,000 units/day)**:
  1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
  2. Navigate to **APIs & Services -> Library**, search for **YouTube Data API v3**, and click **Enable**.
  3. Go to **APIs & Services -> Credentials -> Create Credentials -> API Key**.
  4. Restrict the key to **YouTube Data API v3**.
  5. Add `YOUTUBE_API_KEY=your_key_here` to `~/.config/social-scout/.env`.
- **Optional Transcript Boost**:
  `fetch_youtube.py` works with Python stdlib alone, and automatically uses `youtube-transcript-api` or `yt-dlp` if installed for better reliability:
  ```bash
  pip install youtube-transcript-api yt-dlp
  ```

---

## 2. Discord Setup (Dual-Mode)

### Mode A: Read-Only Bot Mode (Servers You Own/Admin or Where Admins Invite Your Bot)
1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and create a **New Application** (e.g., `SocialScoutReadOnly`).
2. Go to **Bot -> Add Bot**, reset/copy the **Bot Token**, and add `DISCORD_BOT_TOKEN=your_token_here` to `~/.config/social-scout/.env`.
3. Under **Bot -> Privileged Gateway Intents**, enable **Message Content Intent**.
4. Under **OAuth2 -> URL Generator**:
   - Scopes: `bot`
   - Bot Permissions (read-only): `View Channels` (`1024`) + `Read Message History` (`65536`) = permissions integer `66560`.
5. Open the generated invite URL to add the read-only bot to your server(s).

### Mode B: Export Fallback Mode (External Community Servers Where You Are a Member)
> Never use a personal Discord user account token (self-botting violates Discord Terms of Service).

When researching a community server where you cannot add a bot:
1. Export or copy the channel/thread history into a local file (`.json`, `.csv`, `.md`, or `.txt`)—for example using standard JSON exports (such as DiscordChatExporter's JSON schema) or saving a pasted thread excerpt into a `.txt`/`.md` file.
2. Optionally set `DISCORD_EXPORT_DIR=/path/to/your/discord-exports` in `~/.config/social-scout/.env`.
3. Point `social-scout` to that file; `fetch_discord.py ingest-export` will automatically parse timestamps, authors, channels, and apply your exact timeline + topic filter.

---

## 3. X / Twitter Setup (Free-First Third-Party Read Providers)

`social-scout` supports four X modes via `X_PROVIDER` in `~/.config/social-scout/.env`:

1. **`X_PROVIDER=fxtwitter` (Default — 100% Free, Zero API Key)**
   - Uses public FxTwitter / FxEmbed endpoints (`api.fxtwitter.com` and `fxtwitter.com/<handle>/feed.xml`).
   - Great for checking profile info, recent public posts, and expanding specific post/thread URLs at zero cost.
   - *Limitation*: Profile RSS covers recent posts only (not multi-month deep archives).
2. **`X_PROVIDER=twitterapi_io` (Third-Party Read API — Free Starter Credits / Deep Timelines)**
   - Create an account at [twitterapi.io](https://twitterapi.io/) (or any compatible third-party X read API with a free tier/starter credits).
   - Set `X_PROVIDER=twitterapi_io` and `X_API_KEY=your_key_here` in `~/.config/social-scout/.env`.
   - Unlocks paginated multi-month user timelines (`last_tweets`) and topic-scoped search (`from:<handle> <topic>`).
3. **`X_PROVIDER=rss` (Custom RSS/Atom Feed)**
   - Works with self-hosted RSSHub or RSS.app free plan feeds.
   - Set `X_PROVIDER=rss` and `X_RSS_URL_TEMPLATE=https://your-feed-host/twitter/user/{handle}`.
4. **`X_PROVIDER=export` (Local Export Fallback)**
   - Ingests local JSON/CSV/text files or X archive `tweets.js` files offline.

---

## 4. Verify Your Setup

Run:
```bash
python3 .agents/skills/social-scout/scripts/preflight.py
```
