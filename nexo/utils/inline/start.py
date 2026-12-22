import config
from nexo import app
from nexo.button_styles import primary_button, success_button


def start_panel(_):
    buttons = [
        [
            primary_button(
                text=_["S_B_1"], url=f"https://t.me/{app.username}?startgroup=true"
            ),
            success_button(text=_["S_B_2"], url=config.SUPPORT_CHANNEL),
        ],
    ]
    return buttons


def private_panel(_):
    owner_username = (config.OWNER_USERNAME or "").strip().lstrip("@")
    if owner_username:
        owner_button = primary_button(
            text=_["S_B_7"],
            url=f"https://t.me/{owner_username}",
        )
    else:
        owner_button = primary_button(
            text=_["S_B_7"],
            user_id=config.OWNER_ID,
        )

    buttons = [
        [
            primary_button(
                text=_["S_B_1"],
                url=f"https://t.me/{app.username}?startgroup=true",
            )
        ],
        [
            owner_button,
            success_button(text=_["S_B_4"], url=config.SUPPORT_CHAT),
        ],
        [
            success_button(text=_["S_B_2"], url=config.SUPPORT_CHANNEL),
            primary_button(text=_["S_B_8"], url=config.POLICY_URL),
        ],
        [
            primary_button(text=_["S_B_3"], callback_data="open_help"),
        ],
    ]
    return buttons
