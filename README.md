<!-- NEXO MUSIC | Project documentation -->

<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=27&pause=900&color=7C3AED&center=true&vCenter=true&width=650&lines=NEXO+MUSIC;Telegram+Voice+Chat+Music+Bot;Self-hosted.+Community-powered." alt="NEXO MUSIC animated heading" />

<p><strong>A feature-rich Telegram bot for music playback, voice-chat controls, and community utilities.</strong></p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github&color=7c3aed" alt="GitHub stars"></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github&color=2563eb" alt="GitHub forks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge&color=16a34a" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12">
</p>

[Overview](#overview) · [Features](#features) · [Setup](#installation) · [Configuration](#configuration) · [Commands](#commands) · [Deployment](#deployment)

</div>

---

## Overview

**NEXO MUSIC** is a Python application built to play audio and video in Telegram group voice chats. It combines a Telegram bot, assistant clients, media-provider integrations, queue management, and additional group utilities in one self-hosted project.

The repository is intended for operators who can configure Telegram credentials, provide a reachable MongoDB database, and run a Python application on a supported Linux environment. Some integrations depend on external providers and may require their own credentials or may change when upstream services change.

### At a glance

| Item | Details |
|---|---|
| Project | NEXO MUSIC |
| Runtime | Python 3.12 (Docker base image) |
| Telegram client | Kurigram |
| Voice-chat stack | PyTgCalls and NTgCalls |
| Database | MongoDB |
| Media processing | FFmpeg |
| Deployment | Linux VPS or Docker |
| License | MIT — see [LICENSE](LICENSE) |

## Features

<table>
<tr>
<td width="50%" valign="top">

### Music and video
- Audio playback in Telegram group voice chats
- Video playback through the supported voice-chat flow
- Track search and media resolution
- Song download commands where supported

### Player and queue
- Queue display and playback controls
- Pause, resume, skip, and stop actions
- Player information and interactive controls
- Configurable queue and playlist-fetch limits

### Assistant clients
- Telegram assistant session support
- Voice-chat connection and stream handling
- Multiple assistant session configuration slots

</td>
<td width="50%" valign="top">

### Media integrations
- YouTube
- Spotify
- Apple Music
- SoundCloud
- Resso
- Telegram media

Provider functionality is subject to provider availability, access rules, and credentials.

### Community utilities
- Group settings and moderation-related tools
- Help menu and bot status commands
- Lyrics and weather features
- Optional AI, image, and media utilities

### Operations
- Environment-based configuration
- MongoDB-backed application data
- Docker image support
- Optional repository auto-update at startup

</td>
</tr>
</table>

> **Note:** The availability of optional utilities and external media sources can vary by configuration and upstream service. Use the live `/help` panel for the commands enabled in your running instance.

## Playback workflow

```mermaid
flowchart TD
    A([User sends a play request]) --> B[NEXO Telegram bot]
    B --> C[Resolve requested media]
    C --> D[Prepare audio or video stream]
    D --> E[Assistant connects to group voice chat]
    E --> F([Playback])
    F --> G{User action}
    G -->|Next track| C
    G -->|Pause / Resume| F
    G -->|Stop| H([Playback ends])
```

## Technology stack

| Layer | Project technology |
|---|---|
| Application language | Python |
| Telegram API | Kurigram |
| Voice-chat calls | PyTgCalls / NTgCalls |
| Audio/video tools | FFmpeg |
| Database driver | Motor |
| Database server | MongoDB |
| Container runtime | Docker |

## Installation

### Prerequisites

Before installing, prepare:

- Ubuntu or Debian Linux (or another compatible Linux environment)
- Python 3.12 and pip
- Git
- FFmpeg
- Telegram API ID and API hash from [my.telegram.org](https://my.telegram.org)
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- A Telegram assistant session string
- A MongoDB connection URI

### 1. Install system packages

For Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y git ffmpeg python3 python3-venv python3-pip
```

Confirm the tools are available:

```bash
python3 --version
git --version
ffmpeg -version
```

The repository Dockerfile uses Python 3.12. For a native VPS installation, use Python 3.12 to match the container runtime.

### 2. Clone the repository

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

### 3. Create a virtual environment

```bash
python3.12 -m venv venv
source venv/bin/activate
```

If your system exposes Python 3.12 as `python3`, use `python3 -m venv venv`.

### 4. Install Python dependencies

```bash
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

## Configuration

Create your local environment file from the provided template:

```bash
cp sample.env .env
nano .env
```

Set your own required values. Do not copy credentials from public examples or commit your real `.env` file.

### Required configuration

```dotenv
API_ID=your_telegram_api_id
API_HASH=your_telegram_api_hash
OWNER_ID=your_numeric_telegram_user_id
BOT_TOKEN=your_bot_token
STRING_SESSION=your_assistant_session_string
MONGO_DB_URI=your_mongodb_connection_uri
LOGGER_ID=your_log_chat_id
```

At least one assistant session must be configured. The application reads up to five session variables:

- `STRING_SESSION`
- `STRING_SESSION2`
- `STRING_SESSION3`
- `STRING_SESSION4`
- `STRING_SESSION5`

### Core settings

| Variable | Required | Purpose |
|---|:---:|---|
| `API_ID` | Yes | Telegram application ID |
| `API_HASH` | Yes | Telegram application hash |
| `OWNER_ID` | Yes | Numeric Telegram owner ID |
| `BOT_TOKEN` | Yes | BotFather token |
| `STRING_SESSION` | Yes* | Assistant account session; at least one session is required |
| `MONGO_DB_URI` | Yes | MongoDB connection string |
| `LOGGER_ID` | Recommended | Log group or channel ID |
| `QUEUE_LIMIT` | No | Queue size limit; default is 10 |
| `PLAYLIST_FETCH_LIMIT` | No | Playlist fetch limit; defaults to the queue limit |
| `OWNER_USERNAME` | No | Owner username |
| `BOT_USERNAME` | No | Bot username |
| `BOT_NAME` | No | Display name used by the bot |

### Optional integrations and runtime settings

The supplied `sample.env` also documents optional variables. Configure only the services you intend to use.

| Variable | Purpose |
|---|---|
| `COOKIE_URL` | Optional cookie-file source used by supported media flows |
| `API_URL`, `API_KEY` | Optional external API endpoint and key |
| `DEEP_API` | Optional DeepAI integration credential |
| `REPLICATE_API_TOKEN`, `REPLICATE_API_TOKENS` | Optional Replicate credentials |
| `HF_TOKEN`, `HF_TOKENS` | Optional Hugging Face credentials |
| `GENVID_USE_PUBLIC_FALLBACKS` | Controls public fallback use for supported video-generation flows |
| `OCR_SPACE_API_KEY` | Optional OCR.Space credential |
| `ELITE_LLM_API_BASE`, `ELITE_LLM_API_KEY` | Optional LLM service configuration |
| `WORKER_FALLBACK_API_URL`, `WORKER_FALLBACK_API_KEY` | Optional media worker configuration |
| `WORKER_FALLBACK_API_ATTEMPTS` | Worker retry count |
| `WORKER_FALLBACK_API_RETRY_DELAY_MS` | Delay between worker retries |
| `YTPROXY_URL`, `YT_API_KEY` | Optional YouTube proxy configuration |
| `ZEFRON_API_KEY` | Optional Zefron API credential |
| `YOUTUBE_STREAM_HTTP_PROBE_TIMEOUT` | YouTube stream HTTP probe timeout |
| `YOUTUBE_STREAM_PREFLIGHT_TIMEOUT` | YouTube stream preflight timeout |
| `HEROKU_APP_NAME`, `HEROKU_API_KEY` | Optional Heroku deployment configuration |
| `UPSTREAM_REPO`, `UPSTREAM_BRANCH`, `GIT_TOKEN` | Repository update configuration |
| `NEXO_AUTO_GIT_PULL` | Set to `0`, `false`, `no`, or `off` to disable startup auto-update |

For the authoritative variable names and current defaults, refer to the repository's [sample.env](sample.env) and [config.py](config.py).

## Starting the bot

With the virtual environment active and `.env` configured:

```bash
bash start
```

The startup script installs/checks the pinned Kurigram version and then launches the application. The application entry point can also be run directly:

```bash
python -m nexo
```

**Startup update behavior:** the application attempts a fast-forward update from the configured Git remote when it starts. To disable this behavior, add the following to `.env`:

```dotenv
NEXO_AUTO_GIT_PULL=0
```

Avoid running multiple bot instances with the same bot token and assistant session unless you have deliberately configured separate instances.

## Commands

The bot registers the following primary commands with Telegram. Some commands require a group context, admin permissions, owner permissions, a replied media message, or optional API credentials.

### Music and playback

| Command | Description |
|---|---|
| `/play` | Play audio in a voice chat |
| `/vplay` | Play video in a voice chat |
| `/queue` | Show the current queue |
| `/player` | Open player controls |
| `/autoplay` | Toggle similar-song autoplay |
| `/song` | Download a song |
| `/spotify` | Download a Spotify track as audio |
| `/apple` | Download an Apple Music track as audio |
| `/lyrics` | Search for song lyrics |

### Bot and group utilities

| Command | Description |
|---|---|
| `/start` | Start the bot |
| `/help` | Open the help menu |
| `/settings` | Open group settings |
| `/ping` | Check bot status |
| `/autodelete` | Configure automatic deletion of player and queue notices |
| `/vcnotify` | Toggle voice-chat join notifications |
| `/voiceplay` | Control spoken song requests |

### Optional tools

| Command | Description |
|---|---|
| `/gpt` | Ask the AI assistant |
| `/claude` | Ask the Claude-style AI integration |
| `/geminivision` | Analyze a replied image |
| `/editimg` | Edit a replied image with AI |
| `/getdraw` | Generate an AI image |
| `/genvid` | Generate a short AI video |
| `/upscale` | Enhance a replied image |
| `/rmbg` | Remove an image background |
| `/weather` | Get weather information |
| `/insta` | Download Instagram media |
| `/youtube` | Download YouTube media |
| `/facebook` | Download Facebook media |
| `/x` | Download X/Twitter media |
| `/snap` | Download Snapchat media |
| `/tiktok` | Download TikTok media |
| `/movie` | Search movie information |
| `/news` | Get topic news |
| `/encrypt`, `/decrypt` | Private-message encryption utilities |
| `/voiceguard` | Show playback-scoped network security status |
| `/vcstats` | Show voice-chat network health |
| `/vclogs` | Show recent VoiceGuard alerts (owner only) |

The interactive `/help` panel is the source of truth for the complete command catalogue, aliases, and current permission rules. A command may be unavailable if its optional integration is not configured or its module did not load.

## Deployment

### Docker

Build the image from the repository root:

```bash
docker build -t nexo-music .
```

Run the container using your private environment file:

```bash
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

Useful container operations:

```bash
docker ps
docker logs -f nexo-music
docker restart nexo-music
docker stop nexo-music
```

The Dockerfile uses Python 3.12, installs FFmpeg and the project requirements, and starts the application with `python3 -m nexo`.

### Linux VPS

For a VPS deployment, complete the native installation steps, configure `.env`, and run `bash start` from the repository directory. Use a process manager or service supervisor appropriate to your server if you need the bot to restart after a host reboot.

### Hosting platforms

Hosting providers have different runtime, networking, storage, and build requirements. Use the provider's current deployment instructions and make sure all required environment variables are configured securely. Do not assume that a deployment template or one-click configuration exists unless it is present in the current repository.

## Project layout

The main repository components include:

```text
nexo-music/
├── nexo/
│   ├── core/              # Bot, assistant, call and runtime components
│   ├── platforms/         # Media-provider integrations
│   ├── plugins/           # Bot commands and utilities
│   └── utils/             # Shared helpers and utilities
├── strings/               # Text and language resources
├── config.py              # Runtime configuration
├── sample.env             # Environment-variable template
├── requirements.txt       # Python dependencies
├── Dockerfile             # Container build definition
├── start                  # Startup script
└── LICENSE                # MIT license
```

## Troubleshooting

<details>
<summary><strong>Dependency installation fails</strong></summary>

Activate the intended virtual environment and inspect the Python and pip paths:

```bash
which python
python --version
python -m pip --version
python -m pip check
```

Install dependencies from the repository's current requirements file:

```bash
python -m pip install -r requirements.txt
```

</details>

<details>
<summary><strong>FFmpeg is not found</strong></summary>

Install FFmpeg and verify it is on the system path:

```bash
sudo apt install -y ffmpeg
ffmpeg -version
```

</details>

<details>
<summary><strong>Telegram login or session errors</strong></summary>

Confirm that the API ID, API hash, bot token, and assistant session are valid and belong to the intended accounts. Make sure the assistant account can access the target group and that its session has not been revoked. Never share a session string in an issue or support chat.

</details>

<details>
<summary><strong>Voice chat connection or playback errors</strong></summary>

Check that the group voice chat is active, the bot and assistant have the required access, the server can reach Telegram, and the required voice-chat dependencies installed successfully. Review the application logs for the underlying error before changing dependency versions.

</details>

<details>
<summary><strong>MongoDB connection errors</strong></summary>

Verify the MongoDB URI, database credentials, network allow-list, and database service status. Ensure the VPS can reach the database host.

</details>

<details>
<summary><strong>Optional command does not work</strong></summary>

Some commands rely on third-party APIs, credentials, or provider availability. Check the relevant optional variables in `sample.env`, inspect startup logs for plugin-load errors, and consult `/help` in the running bot.

</details>

## Security and responsible operation

- Keep `.env`, bot tokens, assistant session strings, API keys, and database credentials private.
- Do not commit session files, credential files, or private logs.
- Restrict access to the VPS, database, and deployment environment.
- Rotate credentials immediately if they are exposed.
- Use third-party services in accordance with their terms and applicable laws.
- Obtain permission before adding the bot or assistant account to a group.
- Keep backups of configuration and database data in secure storage.

## Contributing

Contributions are welcome. Before opening a pull request:

1. Check existing issues and pull requests to avoid duplicate work.
2. Keep changes focused and explain the reason for the change.
3. Test the affected feature in a suitable environment.
4. Never include credentials, session strings, or private user data.
5. Describe any new environment variables and setup steps in the documentation.

## Support and project links

- **Community:** [KIRU Bots](https://t.me/kiru_bots)
- **Updates:** [NEXO updates](https://t.me/about_deadly_venom)
- **Developer:** [Project developer](https://t.me/ll_deadly_venom_ll)
- **Issues and bug reports:** [GitHub Issues](https://github.com/KIRU-OP/nexo-music/issues)

When reporting a problem, include the relevant error message, Python version, operating system, and steps to reproduce it. Remove tokens, session strings, API keys, database URIs, and personal information from logs before sharing.

## License

NEXO MUSIC is distributed under the **MIT License**. See the [LICENSE](LICENSE) file for the complete license text.

---

<div align="center">

**NEXO MUSIC**  
*Music, controls, and community tools for Telegram voice chats.*

</div>
