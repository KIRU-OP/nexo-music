<!-- NEXO MUSIC | README -->

<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=27&pause=900&color=7C3AED&center=true&vCenter=true&width=650&lines=NEXO+MUSIC;Telegram+Voice+Chat+Music+Bot" alt="NEXO MUSIC" />

<p><strong>Telegram music bot for group voice chats.</strong></p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="Stars"></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="Forks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge" alt="License"></a>
</p>

[Features](#features) · [Installation](#installation) · [Configuration](#configuration) · [Start](#start)

</div>

---

## Overview

NEXO MUSIC is a self-hosted Telegram bot for playing audio and video in group voice chats.

## Features

- Audio and video playback
- Media search and queue management
- Interactive player controls
- Assistant account support
- Additional bot utilities

## Requirements

- Ubuntu / Debian VPS
- Python 3.12, Git and FFmpeg
- Telegram API credentials and bot token
- Assistant session string
- MongoDB database

## Installation

Install the required packages, then clone the repository:

```bash
sudo apt update
sudo apt install -y git ffmpeg python3.12 python3.12-venv python3-pip

git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

Create the virtual environment and install dependencies:

```bash
python3.12 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configuration

Create your environment file:

```bash
cp sample.env .env
nano .env
```

Set the required values:

```dotenv
API_ID=your_api_id
API_HASH=your_api_hash
BOT_TOKEN=your_bot_token
OWNER_ID=your_user_id
LOGGER_ID=your_log_chat_id
STRING_SESSION=your_assistant_session
MONGO_DB_URI=your_mongodb_uri
```

See `sample.env` for optional settings. Keep credentials private.

## Start

```bash
bash start
```

## Commands

Use `/help` in Telegram to view the available commands and usage.

## Docker

```bash
docker build -t nexo-music .
docker run -d --name nexo-music --restart unless-stopped --env-file .env nexo-music
```

## Support

- [Community](https://t.me/kiru_bots)
- [Updates](https://t.me/about_deadly_venom)
- [Report an issue](https://github.com/KIRU-OP/nexo-music/issues)

## License

MIT License. See [LICENSE](LICENSE).
