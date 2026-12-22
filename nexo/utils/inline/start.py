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
    if config.OWNER_PROFILE_URL:
        owner_button = primary_button(
            text=_["S_B_7"],
            url=config.OWNER_PROFILE_URL,
        )
    else:
        owner_button = primary_button(
            text=_["S_B_7"],
            user_id=config.OWNER_PROFILE_ID,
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
