import asyncio
import html
import io
import logging
import os
import unicodedata
import uuid

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from pyrogram import enums, filters
from pyrogram.errors import ChatSendPhotosForbidden, ChatWriteForbidden, TopicClosed
from pyrogram.types import (
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from nexo import app
from nexo.mongo.welcomedb import bump, cool, is_on, set_state

LOGGER = logging.getLogger(__name__)

# ───────────────────────── PATHS ─────────────────────────
BG_PATH = "nexo/assets/vivaan/welcome.png"   # 1672 x 941 transparent overlay
FONT_PATH = "nexo/assets/vivaan/Mukta-SemiBold.ttf"
DOWNLOAD_DIR = "downloads"

# ───────────────────────── BUTTONS ─────────────────────────
BTN_VIEW = "ᴠɪᴇᴡ ᴘʀᴏғɪʟᴇ"
BTN_ADD = "ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘ"

# ───────────────────────── CAPTION ─────────────────────────
CAPTION_TXT = """\
🦚 ᴡᴇʟᴄᴏᴍᴇ ᴛᴏ {chat_title}

👤 Nᴀᴍᴇ : {mention}
🆔 Iᴅ : {uid}
🔗 Usᴇʀɴᴀᴍᴇ : {uname}
👥 Mᴇᴍʙᴇʀs : {count}

✨ ᴡᴇ ᴀʀᴇ ɢʟᴀᴅ ᴛᴏ ʜᴀᴠᴇ ʏᴏᴜ ᴡɪᴛʜ ᴜs."""

# ───────────────────────── IMAGE LAYOUT (1672 x 941) ─────────────────────────
CARD_SIZE = (1672, 941)
DP_SIZE = 960                      # big DP on the right side
DP_POS = (CARD_SIZE[0] - DP_SIZE, -10)
WHITE = (255, 255, 255)
GOLD = (240, 205, 125)
SOFT = (190, 198, 220)

# Small-capital letters that unicode normalisation does not turn into plain ones.
PLAIN = str.maketrans(
    "ᴀʙᴄᴅᴇꜰғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ",
    "ABCDEFFGHIJKLMNOPQRSTUVWYZ",
)
# Boxed letters such as 🅰 and 🅐
PLAIN.update({
    start + i: chr(ord("A") + i)
    for start in (0x1F130, 0x1F150, 0x1F170)
    for i in range(26)
})

# ───────────────────────── ANTI-SPAM SETTINGS ─────────────────────────
JOIN_THRESHOLD = 20     # joins inside TIME_WINDOW that count as a raid
TIME_WINDOW = 10        # seconds
COOL_MINUTES = 5        # base pause after a raid
WELCOME_LIMIT = 5       # welcome cards kept per chat

last_messages: dict[int, list] = {}


# ───────────────────────── HELPERS ─────────────────────────
def _cooldown_minutes(burst: int, threshold: int = JOIN_THRESHOLD, base: int = COOL_MINUTES) -> int:
    """Pause length grows with raid size, capped at 60 minutes."""
    if burst < threshold:
        return 0
    return min(60, base + (burst - threshold) * 2)


def _clean(text: str, fallback: str) -> str:
    """Turn stylish names into plain text and drop what the font cannot draw."""
    text = unicodedata.normalize("NFKC", (text or "").translate(PLAIN))
    font = ImageFont.truetype(FONT_PATH, 32)
    missing = bytes(font.getmask("\U0010fffd"))   # how the "empty box" looks

    kept = []
    for char in text:
        if char.isspace():
            kept.append(" ")
            continue
        if unicodedata.category(char)[0] == "C":   # invisible characters
            continue
        # Decorative marks stacked on letters (Hindi matras are kept).
        if unicodedata.category(char) in ("Mn", "Me") and not "ऀ" <= char <= "ॿ":
            continue
        if bytes(font.getmask(char)) == missing:
            continue
        kept.append(char)

    result = " ".join("".join(kept).split()).strip(" |-_•·~")
    return result or fallback


def _fit_text(draw: ImageDraw.ImageDraw, text: str, max_w: int, start: int, minimum: int):
    """Shrink from `start` to `minimum`; if still too wide, cut and add an ellipsis."""
    for size in range(start, minimum - 1, -2):
        font = ImageFont.truetype(FONT_PATH, size)
        if draw.textlength(text, font=font) <= max_w:
            return font, text

    font = ImageFont.truetype(FONT_PATH, minimum)
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return font, text.rstrip(" |-_•·~") + "…"


def _letter_picture(name: str) -> Image.Image:
    """Stand-in picture with the first letter of the name, for members without a DP."""
    img = Image.new("RGBA", (DP_SIZE, DP_SIZE), (38, 56, 110, 255))
    letter = _clean(name, "?")[0].upper()
    font = ImageFont.truetype(FONT_PATH, DP_SIZE // 2)
    ImageDraw.Draw(img).text((DP_SIZE * 0.6, DP_SIZE / 2), letter, fill=GOLD, font=font, anchor="mm")
    return img


def _background(dp: Image.Image) -> Image.Image:
    """Blurred DP across the whole card, sharp DP on the right with a soft left edge."""
    back = ImageOps.fit(dp.convert("RGB"), CARD_SIZE, Image.LANCZOS)
    back = back.filter(ImageFilter.GaussianBlur(45))
    back = ImageEnhance.Brightness(back).enhance(0.5).convert("RGBA")

    front = ImageOps.fit(dp.convert("RGBA"), (DP_SIZE, DP_SIZE), Image.LANCZOS)
    fade = 360
    mask = Image.new("L", (DP_SIZE, DP_SIZE), 255)
    mask.paste(Image.linear_gradient("L").rotate(90).resize((fade, DP_SIZE)), (0, 0))
    back.paste(front, DP_POS, mask)
    return back


async def _download_dp(client, user) -> str | None:
    """Download the member's own profile photo; None if hidden or not set."""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    target = f"{DOWNLOAD_DIR}/pp_{user.id}_{uuid.uuid4().hex}.jpg"
    try:
        file_id = user.photo.big_file_id if user.photo else None
        if not file_id:
            # The join update often comes without the photo, so ask Telegram for it.
            async for photo in client.get_chat_photos(user.id, limit=1):
                file_id = photo.file_id
        if file_id:
            return await client.download_media(file_id, file_name=target)
    except Exception:
        LOGGER.exception("Could not download DP of user %s", user.id)
    return None


def build_pic(avatar_path: str | None, first_name: str, uid: int, username: str,
              chat_title: str, count: int) -> str:
    """Compose the welcome card and return the saved file path (blocking; run in a thread)."""
    if avatar_path:
        with Image.open(avatar_path) as src:
            card = _background(src)
    else:
        card = _background(_letter_picture(first_name))

    with Image.open(BG_PATH) as overlay:
        card.alpha_composite(overlay.convert("RGBA"))

    draw = ImageDraw.Draw(card)

    def put(x, y, text, max_w, start, minimum, color):
        font, text = _fit_text(draw, text, max_w, start, minimum)
        draw.text((x, y), text, fill=color, font=font, anchor="ls")

    #   x    y    text                                   width  start  min
    put(114, 318, "to " + _clean(chat_title, "our group"), 680, 46, 32, SOFT)
    put(110, 476, _clean(first_name, "New Member"),        640, 84, 44, WHITE)
    put(112, 552, username,                                620, 40, 26, GOLD)
    put(108, 794, str(uid),                                320, 52, 36, WHITE)
    put(498, 794, f"{count:,}",                            280, 52, 36, WHITE)

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    path = f"{DOWNLOAD_DIR}/welcome_{uid}_{uuid.uuid4().hex}.png"
    card.convert("RGB").save(path, optimize=True)
    return path


def _button(text: str, *, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    """Inline button with an optional color: "primary" (blue), "success" (green), "danger" (red).

    Colored buttons (Bot API 9.4+) need a Pyrogram fork that accepts `style`.
    On a build without it, this quietly falls back to a normal button.
    """
    if style:
        try:
            return InlineKeyboardButton(text, style=style, **kwargs)
        except TypeError:
            pass
    return InlineKeyboardButton(text, **kwargs)


def build_caption(chat_title: str, user, username: str, count: int) -> str:
    """Fill CAPTION_TXT (HTML-safe)."""
    mention = f'<a href="tg://user?id={user.id}">{html.escape(user.first_name or "Member")}</a>'
    return CAPTION_TXT.format(
        chat_title=html.escape(chat_title or ""),
        mention=mention,
        uid=user.id,
        uname=html.escape(username),
        count=count,
    )


def build_keyboard(user_id: int, bot_username: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button(BTN_VIEW, style="primary", url=f"tg://openmessage?user_id={user_id}")],
        [_button(BTN_ADD, style="danger", url=f"https://t.me/{bot_username}?startgroup=true")],
    ])


async def _is_admin(client, m: Message) -> bool:
    """True for owners/admins, including anonymous admins posting as the group."""
    if m.sender_chat and m.sender_chat.id == m.chat.id:
        return True
    if not m.from_user:
        return False
    member = await client.get_chat_member(m.chat.id, m.from_user.id)
    return member.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)


async def _bot_username(client) -> str:
    me = client.me or await client.get_me()
    return me.username


# ───────────────────────── /welcome COMMAND ─────────────────────────
@app.on_message(filters.command("welcome") & filters.group)
async def toggle(client, m: Message):
    usage = "**Usage:**\n⦿ /welcome [on|off]\n➤ Vivaan Special Welcome....."
    if len(m.command) != 2 or m.command[1].lower() not in ("on", "off"):
        return await m.reply_text(usage)

    if not await _is_admin(client, m):
        return await m.reply_text("**sᴏʀʀʏ ᴏɴʟʏ ᴀᴅᴍɪɴs ᴄᴀɴ ᴄʜᴀɴɢᴇ ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ sᴛᴀᴛᴜs!**")

    flag = m.command[1].lower()
    enabled = await is_on(m.chat.id)
    if flag == "on" and enabled:
        return await m.reply_text("**ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ ᴀʟʀᴇᴀᴅʏ ᴇɴᴀʙʟᴇᴅ!**")
    if flag == "off" and not enabled:
        return await m.reply_text("**ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ ᴀʟʀᴇᴀᴅʏ ᴅɪsᴀʙʟᴇᴅ!**")

    await set_state(m.chat.id, flag)
    state = "ᴇɴᴀʙʟᴇᴅ" if flag == "on" else "ᴅɪsᴀʙʟᴇᴅ"
    await m.reply_text(f"**{state} ᴡᴇʟᴄᴏᴍᴇ ɪɴ {m.chat.title}**")


# ───────────────────────── NEW MEMBER HANDLER ─────────────────────────
@app.on_chat_member_updated(filters.group, group=-3)
async def welcome(client, update: ChatMemberUpdated):
    old, new = update.old_chat_member, update.new_chat_member
    cid = update.chat.id

    # Only genuine joins: LEFT/BANNED/new -> MEMBER.
    if not (new and new.status == enums.ChatMemberStatus.MEMBER):
        return
    if old and old.status not in (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED):
        return

    # Runs only when an admin has explicitly enabled /welcome (never auto-enabled).
    if not await is_on(cid):
        return

    # Raid protection.
    burst = await bump(cid, TIME_WINDOW)
    if burst >= JOIN_THRESHOLD:
        minutes = _cooldown_minutes(burst)
        await cool(cid, minutes)
        try:
            await client.send_message(
                cid,
                f"**ᴍᴀssɪᴠᴇ ᴊᴏɪɴ ᴅᴇᴛᴇᴄᴛᴇᴅ (x{burst}). "
                f"ᴡᴇʟᴄᴏᴍᴇ ᴍᴇssᴀɢᴇs ᴅɪsᴀʙʟᴇᴅ ғᴏʀ {minutes} ᴍɪɴᴜᴛᴇs.**",
            )
        except TopicClosed:
            pass
        return

    user = new.user
    avatar = img = None
    try:
        avatar = await _download_dp(client, user)

        username = f"@{user.username}" if user.username else "No Username"
        count = await client.get_chat_members_count(cid)

        # Pillow is blocking, so keep it off the event loop.
        img = await asyncio.to_thread(
            build_pic, avatar, user.first_name or "Member", user.id, username,
            update.chat.title, count,
        )

        bot_username = await _bot_username(client)

        caption = build_caption(update.chat.title, user, username, count)
        markup = build_keyboard(user.id, bot_username)
        try:
            sent = await client.send_photo(
                cid,
                img,
                caption=caption,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup,
            )
        except Exception as upload_error:
            # Retry once from an in-memory snapshot if Telegram rejects the
            # first upload checksum; the local image remains untouched.
            if upload_error.__class__.__name__ != "Md5ChecksumInvalid":
                raise
            with open(img, "rb") as photo_file:
                photo_data = io.BytesIO(photo_file.read())
            photo_data.name = os.path.basename(img)
            sent = await client.send_photo(
                cid,
                photo_data,
                caption=caption,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup,
            )

        # Keep only the latest WELCOME_LIMIT cards in this chat.
        history = last_messages.setdefault(cid, [])
        history.append(sent)
        if len(history) > WELCOME_LIMIT:
            try:
                await history.pop(0).delete()
            except Exception:
                pass

    except ChatSendPhotosForbidden:
        # Some groups disable photos while still allowing text messages.
        # Treat this as a normal text-only welcome, not a failed welcome card.
        LOGGER.info("Welcome photo unavailable in chat %s; sending text greeting", cid)
        try:
            await client.send_message(cid, f"Welcome, {user.mention}!")
        except (ChatWriteForbidden, TopicClosed):
            return
    except (ChatWriteForbidden, TopicClosed):
        LOGGER.info("Welcome skipped in chat %s: bot cannot write in this chat", cid)
        return
    except Exception:
        LOGGER.exception("Welcome card failed in chat %s", cid)
        # Other image-pipeline failures also fall back to a plain greeting.
        try:
            await client.send_message(cid, f"Welcome, {user.mention}!")
        except (ChatWriteForbidden, TopicClosed):
            return
    finally:
        # Remove temp files, never the bundled assets.
        for path in (avatar, img):
            if path and os.path.exists(path) and "nexo/assets" not in path:
                try:
                    os.remove(path)
                except OSError:
                    pass
