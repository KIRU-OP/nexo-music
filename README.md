<!-- NEXO MUSIC · README 3.0 -->

<p align="center">
  <img src="https://user-images.githubusercontent.com/73097560/115834477-dbab4500-a447-11eb-908a-139a6edaec5c.gif" width="100%" alt="NEXO Music banner" />
</p>

<h1 align="center">🎧 NEXO MUSIC</h1>

<h3 align="center">A Telegram Voice Chat Music Bot</h3>

<p align="center">
  Stream music in group voice chats, manage playback, and keep your community listening together.
</p>

<p align="center">
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&color=3DDC97&labelColor=101820" alt="GitHub stars" /></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&color=3DDC97&labelColor=101820" alt="GitHub forks" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3DDC97?style=for-the-badge&labelColor=101820" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
</p>

<p align="center">
  <a href="https://t.me/kiru_bots">💬 Support Group</a>
  &nbsp;·&nbsp;
  <a href="https://t.me/about_deadly_venom">📢 Updates Channel</a>
  &nbsp;·&nbsp;
  <a href="https://t.me/ll_deadly_venom_ll">👨‍💻 Developer</a>
</p>

---

## 📖 About

**NEXO MUSIC** is a Python-based Telegram music bot built to play audio in group voice chats. It combines Telegram bot controls with voice-chat assistants, track search, queue management, and media-provider integrations.

This repository includes the bot application, deployment files, environment configuration template, and platform modules. You can run it on a Linux VPS or build it with Docker.

## ✨ Features

### 🎵 Music and playback
- Play supported tracks in Telegram group voice chats.
- Search and load music from configured providers.
- Audio and supported video playback.
- Queue management with configurable limits.
- Playback controls including pause, resume, skip, stop, loop, and shuffle where available.
- Playlist fetching with a configurable import limit.

### 🔌 Provider integrations
The source tree includes integration modules for:
- YouTube
- Spotify
- Apple Music
- SoundCloud
- Telegram
- Resso
- Carbon

Provider behaviour, availability, and playable results depend on the upstream service, credentials, network access, and current implementation. A provider listing does not guarantee that every track or feature is available.

### 🤖 Bot and group utilities
- Telegram voice-chat assistant support.
- Help and command navigation.
- Group utility and management modules.
- Welcome and database-backed bot features.
- Runtime and system statistics.
- Optional AI-related integrations through configured services.

## 🧰 Technology

| Component | Role |
|---|---|
| Python | Application runtime |
| Pyrogram / Kurigram | Telegram client and bot API |
| PyTgCalls / NTgCalls | Telegram voice-chat streaming |
| FFmpeg | Media processing |
| MongoDB / Motor | Database connectivity |
| Docker | Container deployment |

## 📋 Requirements

Before deploying, prepare:

- A Linux server running Ubuntu or Debian, or a Docker-compatible host.
- Python 3.12+ for the documented VPS setup.
- FFmpeg and Git.
- Telegram API credentials from [my.telegram.org](https://my.telegram.org).
- A bot token from [@BotFather](https://t.me/BotFather).
- A MongoDB connection URI.
- A Telegram assistant session string.
- A Telegram log group and its chat ID.

Keep all credentials private. Never commit your `.env` file, bot token, session string, or database URI.

## ⚙️ Configuration

The repository provides [`sample.env`](sample.env) as the environment-variable template.

Create your local configuration:

```bash
cp sample.env .env
```

Open `.env` and fill in the required values.

### Core variables

| Variable | Purpose |
|---|---|
| `API_ID` | Telegram API ID |
| `API_HASH` | Telegram API hash |
| `BOT_TOKEN` | BotFather token |
| `OWNER_ID` | Owner's Telegram numeric ID |
| `LOGGER_ID` | Log group chat ID |
| `MONGO_DB_URI` | MongoDB connection URI |
| `STRING_SESSION` | Telegram assistant session string |

### Optional and tuning variables

| Variable | Purpose |
|---|---|
| `QUEUE_LIMIT` | Maximum queue size (default: 10) |
| `PLAYLIST_FETCH_LIMIT` | Maximum tracks fetched from a playlist |
| `COOKIE_URL` | Optional URL for a YouTube cookies file |
| `SPOTIFY_CLIENT_ID` | Spotify application client ID |
| `SPOTIFY_CLIENT_SECRET` | Spotify application client secret |
| `API_URL` / `API_KEY` | Optional external API configuration |
| `DEEP_API` | Optional DeepAI integration |
| `REPLICATE_API_TOKEN` | Optional Replicate integration |
| `HF_TOKEN` | Optional Hugging Face integration |

Additional variables are documented in `sample.env` and `config.py`. Only configure optional services that you intend to use.

## 🚀 Deployment

### Option 1 — Ubuntu / Debian VPS

Clone the repository:

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

Install system dependencies:

```bash
sudo apt update
sudo apt install -y git ffmpeg python3 python3-venv python3-full
```

Create and activate a virtual environment:

```bash
python3 -m venv venv
source venv/bin/activate
```

Install Python packages:

```bash
python -m pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

Create and edit the environment file:

```bash
cp sample.env .env
nano .env
```

Start NEXO MUSIC:

```bash
bash start
```

Run the start command from the project directory with the virtual environment activated.

### Option 2 — Docker

Clone the repository and enter its directory:

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

Create your environment file and configure it:

```bash
cp sample.env .env
nano .env
```

Build the image:

```bash
docker build -t nexo-music .
```

Run the container:

```bash
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

View container logs:

```bash
docker logs -f nexo-music
```

## 🎛️ Commands

The exact command set can vary with enabled modules and bot configuration. Common music controls include:

| Command | Action |
|---|---|
| `/play` | Play or search for a track |
| `/vplay` | Play supported video media |
| `/skip` | Skip the current track |
| `/pause` | Pause playback |
| `/resume` | Resume playback |
| `/end` | Stop playback |
| `/queue` | Show the current queue |
| `/help` | Open the help menu |

Use the bot's `/help` command for the commands currently available in your deployment.

## 🛠️ Troubleshooting

**The bot does not start**
- Confirm that the virtual environment is active.
- Check that dependencies installed successfully.
- Review the terminal output for the first error, not only the final traceback line.

**Telegram authentication fails**
- Verify `API_ID`, `API_HASH`, and `BOT_TOKEN`.
- Check that the assistant session is valid and has not been revoked.
- Keep the session string private.

**Voice-chat playback does not start**
- Confirm that the bot and assistant have the required permissions in the group.
- Check voice-chat availability and the server's network connectivity.
- Verify that FFmpeg and the Python dependencies are installed.

**A track cannot be played**
- Try another track or provider.
- Provider-side restrictions, unavailable media, and network/API failures can affect playback.

## 🔐 Security

- Keep `.env` out of Git and never share it publicly.
- Do not paste session strings, API keys, or database credentials into issues or support chats.
- Use a dedicated MongoDB database and restrict its access.
- Rotate any credential that may have been exposed.
- Review third-party provider terms and access requirements before enabling integrations.

## 🤝 Support and community

For help, questions, and project updates:

- **Support:** [NEXO Support Group](https://t.me/kiru_bots)
- **Updates:** [NEXO Updates Channel](https://t.me/about_deadly_venom)
- **Developer:** [Contact](https://t.me/ll_deadly_venom_ll)

When reporting a bug, include the relevant error message, Python version, deployment type, and steps to reproduce it. Remove tokens, session strings, and other secrets before sharing logs.

## 📄 License

NEXO MUSIC is distributed under the [MIT License](LICENSE).

---

<p align="center">
  <strong>🎧 NEXO MUSIC</strong><br />
  <sub>Music for your Telegram voice chats.</sub><br /><br />
  <a href="https://github.com/KIRU-OP/nexo-music">Repository</a>
  &nbsp;·&nbsp;
  <a href="https://t.me/kiru_bots">Community</a>
</p>

<p align="center">
  <img src="https://user-images.githubusercontent.com/73097560/115834477-dbab4500-a447-11eb-908a-139a6edaec5c.gif" width="100%" alt="" />
</p>
