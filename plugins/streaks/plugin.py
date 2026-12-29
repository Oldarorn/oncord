# SPDX-License-Identifier: GPL-3.0-or-later
# The idea is from Equicord's Streaks by Moowi and thororen,
# GPL-3.0-or-later, Copyright (c) 2026 Vendicated and contributors.
"""Counts the days in a row on which you and someone both wrote in your DM, from the messages that pass by anyway, and
shows the number as a badge on their profile. A badge is in no form, so it can't be saved as anything.

streaks.json has, per account and person, only days as date.toordinal(): "both" the stretches on which you both wrote,
"one" the days on which only one of you did yet (1 you, 2 they)."""

import copy
import datetime
import io
import json
import re
import threading

import oncord_guilds
from files import until_written, write_atomic
from logs import log, what
from oncord_api import created_ms, data_dir, define_settings, messages_in, this_account
from pictures import Pictures

NAME = "Streaks"
DESCRIPTION = "Shows on profiles how many days in a row you both wrote in your DM"
CATEGORY = "Profiles"
HOW = "It only counts messages that Discord loads while it's on"
RESTART_NEEDED = False
EVENTS = ("READY", "READY_SUPPLEMENTAL", "CHANNEL_CREATE", "MESSAGE_CREATE")

DM = 1
WRITTEN = (0, 19)  # a message, a reply: not a call or a pin
YOU, THEY = 1, 2
KEEP = 30  # days. Discord may still load the messages of days on which this PC was off
FILE = data_dir() / "streaks.json"
PROFILE = re.compile(r"^/users/(\d+)/profile$")
BADGE = "oncord_streak"
ICON = re.compile(r"^/badge-icons/streak_oncord_(\d{1,5})\.\w+$")

SETTINGS = define_settings(
    NAME,
    {
        "smallest": {
            "type": "number",
            "label": "Smallest streak",
            "description": "Hides shorter streaks, but profiles you already opened change after a restart",
            "default": 2,
        },
    },
)

lock = threading.RLock()
streaks = {}  # account -> {person: {"both": [[first day, last day], ...], "one": {day: YOU or THEY}}}
dms = {}  # (account, channel id) -> the other person
pictures = Pictures(keep=64)


def today():
    return datetime.date.today().toordinal()


def day_of(message_id):
    """In this PC's time zone. None if that is no real time."""
    try:
        return datetime.datetime.fromtimestamp(created_ms(message_id) / 1000).toordinal()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# The days


def joined(stretches):
    out = []
    for first, last in sorted(stretches):
        if out and first <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], last)
        else:
            out.append([first, last])
    return out


def mark(entry, day, by):
    """True if that is new."""
    if any(first <= day <= last for first, last in entry["both"]):
        return False
    before = entry["one"].get(day, 0)
    if before | by == before:
        return False
    if before | by == YOU | THEY:
        entry["one"].pop(day, None)
        entry["both"] = joined([*entry["both"], [day, day]])
    else:
        entry["one"][day] = by
    return True


def newest_of(people):
    """The last day with a message, None if there is none. This PC's clock may be wrong, so it only rules out days that
    can't be."""
    days = [last for entry in people.values() for _first, last in entry["both"]]
    days += [day for entry in people.values() for day in entry["one"]]
    return max((day for day in days if day <= today() + 1), default=None)


def tidy(entry, newest):
    """Forgets old days. One just before a stretch stays, as older messages can still make that longer."""
    entry["both"] = [s for s in entry["both"] if s[1] >= newest - KEEP]
    starts = {first for first, _last in entry["both"]}
    entry["one"] = {day: by for day, by in entry["one"].items() if day >= newest - KEEP or day + 1 in starts}


def tidy_people(people, some):
    """some: the ones to look at."""
    newest = newest_of(people)
    for person in some if newest else ():
        tidy(people[person], newest)
        if not people[person]["both"] and not people[person]["one"]:
            del people[person]


def streak(account, person):
    """(days, who wrote today). A streak ends when a whole day goes by without both of you."""
    now = today()
    with lock:
        entry = (streaks.get(account) or {}).get(person)
        if not entry or not entry["both"]:
            return 0, 0
        first, last = entry["both"][-1]
        wrote = YOU | THEY if last >= now else entry["one"].get(now, 0)
    return (last - first + 1, wrote) if last >= now - 1 else (0, 0)


# The file


def read_entry(saved):
    both = joined([int(first), int(last)] for first, last in saved["both"] if int(first) <= int(last))
    return {"both": both, "one": {int(day): int(by) for day, by in saved["one"].items() if int(by) in (YOU, THEY)}}


def load():
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
        accounts = saved.items()
    except FileNotFoundError:
        return
    except (OSError, ValueError, AttributeError) as error:
        log.warning("Streaks: %s is unreadable, counting anew: %s", FILE.name, what(error))
        return
    with lock:
        for account, found in accounts:
            people, bad = {}, 0
            for person, entry in found.items() if isinstance(found, dict) else ():
                try:
                    people[person] = read_entry(entry)
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    bad += 1
            if bad:
                log.warning("Streaks: %s people in %s are unreadable, counting anew for them", bad, FILE.name)
            tidy_people(people, list(people))
            if people:
                streaks[account] = people


def _write():
    with lock:
        write_atomic(FILE, json.dumps(streaks, separators=(",", ":")))


# The messages


def note_dms(channels):
    account = this_account()
    for c in channels or []:
        if not account or not isinstance(c, dict) or c.get("type") != DM or not c.get("id"):
            continue
        ids = c.get("recipient_ids") or [u.get("id") for u in c.get("recipients") or [] if isinstance(u, dict)]
        if len(ids) == 1 and ids[0]:
            dms[account, str(c["id"])] = str(ids[0])


def person_in(account, msg):
    """The other one in this DM, or None if it isn't one or that isn't known."""
    cid = str(msg.get("channel_id"))
    person = dms.get((account, cid))
    if person:
        return person
    channel = oncord_guilds.channel(cid) or {}
    if msg.get("guild_id") or channel.get("guild_id") or DM not in (msg.get("channel_type"), channel.get("type")):
        return None
    ids = [str(u.get("id")) for u in channel.get("recipients") or []]
    author = str(msg["author"].get("id"))
    # a DM between two accounts of yours is known only from the side of one
    person = next((uid for uid in (*ids, author) if uid != account), None)
    if person:
        dms[account, cid] = person
    return person


def count(messages):
    account = this_account()
    if not account:  # two accounts, and it isn't certain whose these are
        return
    now, before = today(), {}
    with lock:
        for msg in messages:
            author = msg.get("author")
            if not isinstance(author, dict) or not author.get("id") or author.get("bot") or msg.get("webhook_id"):
                continue
            if msg.get("type", 0) not in WRITTEN:
                continue
            day, person = day_of(msg.get("id")), person_in(account, msg)
            by = {account: YOU, person: THEY}.get(str(author["id"]))
            if not person or not by or day is None or day > now + 1:  # Discord's clock can be a little ahead
                continue
            people = streaks.setdefault(account, {})
            before.setdefault(person, copy.deepcopy(people.get(person)))
            mark(people.setdefault(person, {"both": [], "one": {}}), day, by)
        if not before:
            return
        tidy_people(people, before)
        changed = any(people.get(person) != entry for person, entry in before.items())
    if changed:  # a day long ago is forgotten at once
        until_written(FILE, _write)


def on_dispatch(event, data):
    if not isinstance(data, dict):
        return False
    if event == "MESSAGE_CREATE":
        if not data.get("guild_id"):
            count([data])
    elif event == "CHANNEL_CREATE":
        note_dms([data])
    elif event in ("READY", "READY_SUPPLEMENTAL"):
        note_dms(data.get("private_channels"))
        note_dms(data.get("lazy_private_channels"))
    return False


# The badge


MISSING = {0: ", you both need to write today", YOU: ", they need to write today", THEY: ", you need to write today"}


def text_for(days, wrote):
    return f"DM streak: {days} {'day' if days == 1 else 'days'}{MISSING.get(wrote, '')}"


def add_badge(uid, data):
    account = this_account()
    if not account or uid == account:
        return False
    days, wrote = streak(account, uid)
    if not days or days < SETTINGS.store.smallest:
        return False
    have = data.get("badges")
    have = have if isinstance(have, list) else []
    badge = {"id": BADGE, "description": text_for(days, wrote), "icon": f"streak_oncord_{days}"}
    # Discord shows six and hides the rest, so it goes before Discord's own, but after those of oncord
    at = 0
    while at < len(have) and isinstance(have[at], dict) and str(have[at].get("icon")).startswith("oncord_"):
        at += 1
    data["badges"] = [*have[:at], badge, *have[at:]]
    return True


def on_response(req, data):
    if req.method != "GET":
        return False
    profile = PROFILE.match(req.oncord_path)
    if profile:
        return isinstance(data, dict) and add_badge(profile.group(1), data)
    found = messages_in(data=data, path=req.oncord_path)
    if found:
        count(found)
    return False


SIZE, FINER = 96, 4  # px, drawn larger and shrunk for smooth edges
TIPS = ((50, 0), (74, 20), (92, 52), (8, 52), (20, 28), (34, 38))  # in % of the size, above the round part
ORANGE, WHITE = (240, 96, 16, 255), (255, 255, 255, 255)


def draw(days):
    """A flame with the number on it. Pillow is imported here to keep oncord's start quick."""
    from PIL import Image, ImageDraw, ImageFont

    big = SIZE * FINER
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.polygon([(x * big / 100, y * big / 100) for x, y in TIPS], fill=ORANGE)
    pen.ellipse((big * 0.05, big * 0.27, big * 0.95, big * 0.99), fill=ORANGE)
    size = {1: 0.62, 2: 0.56, 3: 0.44}.get(len(days), 0.3) * big
    font = ImageFont.load_default(size)
    pen.text((big / 2, big * 0.66), days, fill=WHITE, font=font, anchor="mm", stroke_width=big // 64, stroke_fill=WHITE)
    out = io.BytesIO()
    image.resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(out, "PNG")
    return out.getvalue()


def on_cdn(req):
    m = ICON.match(req.path.split("?")[0])
    return pictures.answer(m.group(1), draw) if m else None


load()
