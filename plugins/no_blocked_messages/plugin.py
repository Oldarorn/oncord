# SPDX-License-Identifier: GPL-3.0-or-later
# Parts are based on phoecord's no_blocked_messages.rs, GPL-3.0-or-later,
# Copyright (C) 2026 Cheterin Group.
# Other parts are based on Vencord's NoBlockedMessages (index.ts), GPL-3.0-or-later,
# Copyright (c) 2022 Vendicated and contributors. Changed for oncord, December 2026.
"""Takes messages of blocked and ignored people out of what Discord sends."""

import blocked_people
from oncord_api import DROP, define_settings

NAME = "NoBlockedMessages"
DESCRIPTION = "Removes every trace of blocked people's messages"
CATEGORY = "Chat"

SETTINGS = define_settings(
    NAME,
    {
        "applyToIgnoredUsers": {
            "type": "bool",
            "label": "Ignored users too",
            "description": "Treats people you ignore like people you blocked",
            "default": True,
        },
    },
)


def author_id(m):
    return (m.get("author") or {}).get("id") if isinstance(m, dict) else None


def hidden_people():
    people = blocked_people.blocked()
    return people | blocked_people.ignored() if SETTINGS.store.applyToIgnoredUsers else people


EVENTS = ("MESSAGE_CREATE",)


def on_dispatch(event, data):
    return DROP if event == "MESSAGE_CREATE" and author_id(data) in hidden_people() else False


def on_response(req, data):
    if req.oncord_path.endswith("/messages") and isinstance(data, list):
        people = hidden_people()
        kept = [m for m in data if author_id(m) not in people]
        if len(kept) != len(data):
            data[:] = kept
            return True
    return False
