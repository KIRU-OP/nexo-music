<!-- NEXO MUSIC | Project documentation -->

<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=27&pause=900&color=7C3AED&center=true&vCenter=true&width=650&lines=NEXO+MUSIC;Telegram+Voice+Chat+Music+Bot" alt="NEXO MUSIC" />

<p><strong>A self-hosted music bot for Telegram group voice chats.</strong></p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="GitHub stars"></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="GitHub forks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge" alt="License"></a>
</p>

[Overview](#overview) · [Features](#features) · [Requirements](#requirements) · [Installation](#installation) · [Configuration](#configuration) · [Start](#start) · [Commands](#commands) · [Docker](#docker)

</div>

---

## Overview

NEXO MUSIC is an open-source Telegram bot built to play audio and video in group voice chats. It brings together media search, playback controls, queue management, assistant sessions, and additional bot utilities in a self-hosted application.

This repository contains the application source code and the configuration template required to run your own instance.

## Features

- Audio and video playback in Telegram group voice chats
- Media search through supported providers
- Queue management and interactive player controls
- Assistant account support
- Group settings and utility commands
- Optional integrations configured through environment variables

*Provider availability and optional features depend on the configuration and the services involved.*

## Requirements

Before installation, prepare the following:

- A Linux VPS running Ubuntu or Debian
- Python 3.12
- Git and FFmpeg
- A Telegram bot token
- Telegram API ID and API hash
- At least one assistant account session string
- A MongoDB connection URI
- A Telegram group or channel configured for bot logging and voice-chat startup checks

Make sure Python 3.12 and its virtual-environment module are available on your server. Package names and availability can differ between Ubuntu and Debian releases.

## Installation

The following steps install NEXO MUSIC directly on an Ubuntu/Debian VPS. Run the commands in order.

**1. Update the system and install system packages**

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git ffmpeg python3-pip
```

Confirm that Python 3.12 is available:

```bash
python3.12 --version
```

If the command is not found, install Python 3.12 and its venv package using a trusted package source supported by your Linux release before continuing.

**2. Clone the repository**

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

**3. Create and activate the virtual environment**

```bash
python3.12 -m venv venv
source venv/bin/activate
```

**4. Install Python dependencies**

```bash
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

Keep the virtual environment activated for the configuration and startup steps below.

## Configuration

Create your local environment file from the provided template:

```bash
cp sample.env .env
nano .env
```

Enter your own values for the core settings:

```dotenv
API_ID=your_api_id
API_HASH=your_api_hash
BOT_TOKEN=your_bot_token
OWNER_ID=your_telegram_user_id
LOGGER_ID=your_log_chat_id
STRING_SESSION=your_assistant_session
MONGO_DB_URI=your_mongodb_uri
```

**Configuration notes**

- Get `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org).
- Create your Telegram bot and obtain `BOT_TOKEN` through [@BotFather](https://t.me/BotFather).
- Set `OWNER_ID` to your Telegram user ID and `LOGGER_ID` to the chat ID used for bot logs.
- Generate a Pyrogram assistant session string and set it as `STRING_SESSION`. Additional assistant session variables are available in `sample.env`.
- Set `MONGO_DB_URI` to a working MongoDB connection string.
- Review `sample.env` for optional provider keys, API endpoints, and feature settings.

Save the file before starting the bot. Do not share your session string, bot token, database URI, or other private credentials.

## Start

With the virtual environment activated and `.env` configured, start the application using the project startup script:

```bash
bash start
```

The startup script checks the required Telegram integration dependency before launching the bot. Keep the process running while the bot is in use.

## Commands

The following are some commonly used commands:

| Command | Description |
|---|---|
| `/start` | Start the bot |
| `/help` | View available commands |
| `/play` | Play audio in a voice chat |
| `/vplay` | Play video in a voice chat |
| `/song` | Find and download a song |
| `/queue` | View the current queue |
| `/player` | Open playback controls |
| `/pause` · `/resume` | Pause or resume playback |
| `/skip` · `/end` | Skip the current track or stop playback |

Use `/help` in Telegram for the complete command list and current command availability.

## Docker

The repository includes a Dockerfile based on Python 3.12. Build the image from the project root:

```bash
docker build -t nexo-music .
```

Create and configure the `.env` file as described in the Configuration section, then run the container:

```bash
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

To view the container logs:

```bash
docker logs -f nexo-music
```

## Project structure

```text
nexo-music/
├── nexo/              # Bot application and modules
├── strings/           # Text and language resources
├── config.py          # Environment-based configuration
├── sample.env         # Environment variable template
├── requirements.txt   # Python dependencies
├── Dockerfile         # Docker image definition
├── start              # Startup script
└── LICENSE            # MIT license
```

## Troubleshooting

- **Python version error:** Confirm that Python 3.12 is installed and that the virtual environment was created with `python3.12`.
- **Dependency or import error:** Activate the project virtual environment and reinstall dependencies from `requirements.txt`.
- **Configuration error:** Check that required values in `.env` are present and correctly formatted. Do not add quotes unless the value requires them.
- **Assistant session error:** Confirm that at least one valid assistant session string is configured.
- **Voice-chat startup error:** Check the configured log chat and ensure its voice chat is active when required by the startup check.

When requesting support, share the relevant error output only after removing tokens, session strings, database credentials, and other sensitive values.

## Security

- Keep `.env` private and never commit it to the repository.
- Never publish bot tokens, assistant sessions, API keys, or database credentials.
- Restrict access to your VPS and database.
- Review third-party provider requirements before enabling optional integrations.

## Contributing

Contributions are welcome. Submit focused pull requests with a clear description of the change. Test your changes before opening a pull request and do not include credentials, private logs, or personal data.

## Links

- [Community](https://t.me/kiru_bots)
- [Updates](https://t.me/about_deadly_venom)
- [Report an issue](https://github.com/KIRU-OP/nexo-music/issues)

## License

NEXO MUSIC is distributed under the MIT License. See the [LICENSE](LICENSE) file for details.

---

<div align="center">

<strong>NEXO MUSIC</strong> · Telegram Voice Chat Music Bot

</div>
