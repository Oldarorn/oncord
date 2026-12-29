# SPDX-License-Identifier: GPL-3.0-or-later
# The idea is from Equicord's ClipUpload by qdnx, BachLe2000, pandaptable, Nyro and Jahsohsani,
# GPL-3.0-or-later, Copyright (c) 2026 Vendicated and contributors. What Discord wants in a clip was
# learned from it too.
"""Sends a video file as a Discord clip. native.c has the entry in the chat bar's "+", which asks for `pick <channel>`.
A dialog asks first, and only a yes sends anything.

Discord takes a video as a clip when the requests say so and the file ends with a mark. The mark is added while the file
is read for the upload, so yours never changes. So is the taking out of what cameras and apps write beside the
picture and sound. Nothing is said about the game or who was in it. Discord may allow clips to be larger than other
files, and a wrong label mustn't get round that: above what everyone may send, Discord is first asked for a place for an
ordinary file of that size."""

import contextlib
import datetime
import itertools
import os
import threading
import urllib.error
import uuid

import account
import dialogs
import file_picker
import oncord_guilds
from discord_data import new_id
from logs import log, what
from oncord_api import api, names_to_send, notify, this_account, upload, user_action

NAME = "ClipUpload"
DESCRIPTION = "Sends a video file from your PC as a Discord clip"
CATEGORY = "Chat"
HOW = 'In the chat bar\'s "+": Send Video as Clip'
RISK = "Tells Discord your video was recorded with its Clips feature, which isn't true"
NATIVE = True
RESTART_NEEDED = False

ENDINGS = (".mp4", ".m4v")
CLIP = uuid.UUID("a1c85299-3346-4db8-88f0-83f57a75a5ef").bytes
MARK = b"uuid" + CLIP
END = (4 + len(MARK)).to_bytes(4, "big") + MARK  # a whole MP4 box, so players skip it

MB = 1024 * 1024
EVERYONE = 20 * MB  # docs.discord.com/developers/reference, "Uploading Files"
MOST = {0: EVERYONE, 3: 50 * MB}  # without Nitro and with Nitro Basic. The others' limits aren't certain
TITLE = 80  # characters, as many as the question shows
SLOW = 20 * MB

NOT_A_CLIP = 50174  # Discord's error codes
TOO_LARGE = 40005
NO_ACCESS = (50001, 50013)

NOT_MP4 = "That isn't an MP4 video, whatever its name says. Nothing was sent."
DAMAGED = "That video is damaged or not complete. Nothing was sent."
CHANGED = "The video changed since you chose it. Nothing was sent. Choose it again."
CHANGED_LATE = "The video changed while it was uploading, so the clip wasn't posted. Choose it again."
BUSY = "A window to choose a file is open already. Use it or close it first."
UNSURE = "oncord isn't sure which account this is for. Click in Discord and try again. Nothing was sent."
SWITCHED = "You're on another account now. Nothing was sent. Choose the video again."
NO_WINDOW = "Couldn't open a window to choose a video. On Linux it needs a desktop portal, zenity or kdialog."

question = {}  # the open dialog's: {"id", "do"}
_numbers = itertools.count(1)


class Failed(Exception):
    """As the notice says it."""


def on_command(args):
    word, _, number = (args or "").partition(" ")
    if not (number.isascii() and number.isdigit()):
        return
    if word == "pick":
        run(choose, number)
    elif word == "send" and question.get("id") == number:
        do = question["do"]
        question.clear()
        run(do)


def run(fn, *args):
    def work():
        try:
            fn(*args)
        except Failed as why:
            notify(str(why))

    threading.Thread(target=user_action(work), daemon=True, name="oncord-clip").start()


def choose(cid):
    who = this_account()
    if not who:
        raise Failed(UNSURE)
    if file_picker.is_open():
        raise Failed(BUSY)
    paths = file_picker.pick("Choose a video", ending=ENDINGS, about="MP4 videos")
    if paths is None:
        raise Failed(NO_WINDOW)
    if not paths:
        return
    video = Video(paths[0])
    most = limit(cid)
    if most and video.size > most:
        raise Failed(f"That video is too large. You can send up to {most // MB} MB here. Nothing was sent.")
    (name,) = names_to_send([paths[0].name])
    title = " ".join(name.rpartition(".")[0].split())
    title = title if len(title) <= TITLE else title[: TITLE - 1].rstrip() + "\u2026"
    number = str(next(_numbers))
    question.update(id=number, do=lambda: send(cid, video, name, title, who))
    fields = [("To", place(cid)), ("Title", title), ("Date", video.shown), ("Size", size_of(video.size))]
    if video.more:
        fields.append(("Extra data", "Stays in, and may show where it was filmed"))
    if not dialogs.show(
        NAME,
        "Send this video as a clip?",
        "Discord will show it as one of its own clips. No game and no people are named. "
        "Notes about the camera and place are left out where oncord finds them. Some may be inside the picture or sound.",
        fields=fields,
        buttons=[("Send Clip", f"send {number}"), ("Cancel", "")],
        once=True,
    ):
        question.clear()
        raise Failed("Discord can't show oncord's question at the moment. Nothing was sent.")


def size_of(n):
    return f"{n / MB:.1f} MB" if n >= MB / 10 else f"{n / 1024:.0f} KB"


def place(cid):
    """The channel and its server, or whose DM it is."""
    c = oncord_guilds.channel(cid, ask=True) or {}
    name = c.get("name")
    if c.get("guild_id"):
        server = oncord_guilds.guild_name(c["guild_id"], ask=True) or "a server"
        mark = "" if c.get("type") in oncord_guilds.THREAD_TYPES else "#"
        return f"{mark}{name} in {server}" if name else f"A channel in {server}"
    people = [u.get("global_name") or u.get("username") or "" for u in c.get("recipients") or []]
    return name or ", ".join(filter(None, people)) or "The chat where you clicked"


def limit(cid):
    """What this account may send there as any other file, or None if that isn't certain."""
    c = oncord_guilds.channel(cid) or {}
    if c.get("guild_id"):
        boosted = (oncord_guilds.guild(c["guild_id"]) or {}).get("premium_tier") != 0
    else:
        boosted = c.get("type") not in (1, 3)  # not known to be a DM or a group
    return None if boosted else MOST.get((account.profiles.get(this_account()) or {}).get("premium_type"))


# The file. An MP4 is boxes in a row, some with more boxes inside: 4 bytes length, 4 letters, what is in it
# (ISO/IEC 14496-12, 4.2)

# What playing needs. Any other box is emptied: who made the video, with what and where, the maker's own boxes, and
# Discord's mark with who was in a real clip
NEEDED = {
    b"": b"ftyp styp moov moof mfra mdat sidx ssix",
    b"moov": b"mvhd trak mvex",
    b"mvex": b"mehd trex",
    b"trak": b"tkhd edts tref mdia",
    b"edts": b"elst",
    b"mdia": b"mdhd hdlr minf elng",
    b"minf": b"vmhd smhd hmhd sthd nmhd gmhd hdlr dinf stbl",
    b"dinf": b"dref",
    b"stbl": b"stsd stts ctts cslg stsc stsz stz2 stco co64 stss stps stsh padb stdp sdtp sbgp sgpd subs saiz saio",
    b"moof": b"mfhd traf",
    b"traf": b"tfhd tfdt trun sdtp sbgp sgpd subs saiz saio",
    b"mfra": b"tfra mfro",
}  # no box is inside itself here, so a file can't nest them endlessly
NEEDED = {name: frozenset(inside.split()) for name, inside in NEEDED.items()}
TIMES = (b"mvhd", b"tkhd", b"mdhd")  # start with when it was made and changed
NOTES = (b"udta", b"meta", b"uuid", b"free", b"skip")
MOST_BOXES = 200_000


class Video:
    """What the upload is made of. Failed if it can't be a clip."""

    def __init__(self, path):
        self.path = path
        self.edits = []  # (from, to, the new bytes; None for zeros), in order
        self.kinds = set()  # of its tracks
        self.kind = b""  # of the track that is being read
        self.boxes = 0
        try:
            with path.open("rb") as f:
                self.stat = self.look(f)
                self.date = datetime.datetime.fromtimestamp(self.stat[1] / 1e9, datetime.UTC)
                self.shown = self.date.astimezone().strftime("%Y-%m-%d %H:%M")
                self.read(f, self.stat[0])
        except (OSError, OverflowError, ValueError) as error:
            log.warning("ClipUpload: a video didn't open: %s", what(error))
            raise Failed("That video can't be read. Nothing was sent.") from error
        self.edits.sort(key=lambda e: e[0])
        self.size = self.end + len(END)
        self.more = bool(self.kinds - {b"vide", b"soun"})  # subtitles too: drones write the place there

    def look(self, f):
        s = os.fstat(f.fileno())
        return s.st_size, s.st_mtime_ns

    def read(self, f, size):
        names = set()
        self.end = size
        for name, at, inside, end in self.walk(f, 0, size, top=True):
            if not names and name != b"ftyp":
                raise Failed(NOT_MP4)
            names.add(name)
            if name == b"ftyp":
                f.seek(inside)
                if f.read(4) == b"qt  ":
                    raise Failed("That is a MOV video with another name. A clip has to be an MP4. Nothing was sent.")
            self.clean(f, b"", name, at, inside, end)
        if b"moov" not in names or b"mdat" not in names:
            raise Failed(DAMAGED if names else NOT_MP4)
        if b"vide" not in self.kinds:
            raise Failed("There is no video in that file. Nothing was sent.")

    def clean(self, f, parent, name, at, inside, end):
        """Notes the edits for one box and those inside it."""
        if name not in NEEDED[parent]:
            self.blank(at, inside, end)
        elif name in NEEDED:
            if name == b"trak":
                self.kind = b""
            # what kind of track it is comes first: `sample` needs it
            for child in sorted(self.walk(f, inside, end), key=lambda box: box[0] != b"hdlr"):
                self.clean(f, name, *child)
            if name == b"trak":
                self.kinds.add(self.kind)  # b"" if it doesn't say
        elif name in TIMES:
            f.seek(inside)
            self.zero(inside + 4, inside + (20 if f.read(1) == b"\1" else 12), end)
        elif name == b"hdlr":
            self.zero(inside + 12, end, end)  # its name, often the camera's
            if parent == b"mdia":
                f.seek(inside + 8)
                self.kind = f.read(4)
        elif name == b"dref":
            for _, _, within, stop in self.walk(f, inside + 8, end):
                self.zero(within + 4, stop, stop)  # where another file would be
        elif name == b"stsd":
            for _, _, within, stop in self.walk(f, inside + 8, end):
                self.sample(f, within, stop)

    def sample(self, f, inside, stop):
        """How a track is encoded: some numbers, the encoder's name, then boxes the player needs."""
        if self.kind == b"vide":
            self.zero(inside + 42, inside + 74, stop)
            first = inside + 78
        elif self.kind == b"soun":
            f.seek(inside + 8)
            first = inside + 28 + {1: 16, 2: 36}.get(int.from_bytes(f.read(2), "big"), 0)
        else:
            return
        with contextlib.suppress(Failed):  # not always boxes to the end
            for name, at, within, end in self.walk(f, first, stop):
                if name in NOTES:
                    self.blank(at, within, end)

    def walk(self, f, at, stop, top=False):
        """(its name, where it starts, where its inside does, where it ends) of each box."""
        while at < stop:
            self.boxes += 1
            f.seek(at)
            head = f.read(min(20, stop - at))
            if top and at and head == MARK:  # only the mark, without its length
                self.end = at
                return
            if not top and stop - at < 8:  # too short for a box: some apps end a list with zeros
                self.zero(at, stop, stop)
                return
            size, name, inside = int.from_bytes(head[:4], "big"), head[4:8], at + 8
            if size == 1:
                size, inside = int.from_bytes(head[8:16], "big"), at + 16
            elif not size and top:  # up to the end of the file, where the mark goes now
                size = stop - at
                if size >= 1 << 32:
                    raise Failed(DAMAGED)
                self.edits.append((at, at + 4, size.to_bytes(4, "big")))
            if inside > stop or at + size > stop or at + size < inside or self.boxes > MOST_BOXES:
                raise Failed(DAMAGED if at else NOT_MP4)
            yield name, at, inside, at + size
            at += size

    def blank(self, at, inside, end):
        """An empty box of the same length: everything else stays where the file says it is."""
        self.edits.append((at + 4, at + 8, b"free"))
        self.zero(inside, end, end)

    def zero(self, start, stop, end):
        if start < min(stop, end):
            self.edits.append((start, min(stop, end), None))

    def changed(self):
        try:
            with self.path.open("rb") as f:
                return self.look(f) != self.stat
        except OSError:
            return True

    def through(self, f):
        if self.look(f) != self.stat:
            raise OSError("the file changed")
        return Clip(f, self.end, self.edits)


class Clip:
    """The file as it goes to Discord, read bit by bit."""

    def __init__(self, f, end, edits):
        self.f, self.end, self.edits = f, end, edits
        self.at, self.next, self.tail = 0, 0, END  # next: the first edit that isn't done

    def read(self, n=-1):
        n = MB if n is None or n < 0 else n
        if self.at == self.end:
            data, self.tail = self.tail[:n], self.tail[n:]
            return data
        data = bytearray(self.f.read(min(n, self.end - self.at)))
        if n and not data:
            raise OSError("the file got shorter")
        after = self.at + len(data)
        while self.next < len(self.edits) and self.edits[self.next][0] < after:
            start, stop, new = self.edits[self.next]
            a, b = max(start, self.at), min(stop, after)
            if a < b:
                data[a - self.at : b - self.at] = new[a - start : b - start] if new else bytes(b - a)
            if stop > after:
                break  # it goes on in the next bit
            self.next += 1
        self.at = after
        return bytes(data)


# Sending it


def refused(status, data):
    data = data if isinstance(data, dict) else {}
    code = data.get("code")
    if data.get("oncord"):
        why = "Too many requests at the moment. Try again in a minute."
    elif not status:
        why = "Discord didn't answer. Try again."
    elif code == NOT_A_CLIP:
        why = "Discord doesn't take this video as a clip. It has to be an MP4 with H.264 video and AAC sound."
    elif code == TOO_LARGE or status == 413:
        why = "Discord says it's too large for your account."
    elif code in NO_ACCESS:
        why = "You can't send files in this channel."
    elif status == 429:
        why = "Discord asks to wait a little. Try again in a minute."
    else:
        why = f"Discord said {status}" + (f": {data['message']}" if data.get("message") else ".")
    return Failed(f"The clip wasn't sent. {why}")


def slot_in(data):
    """(where the file goes, its name there), or None."""
    try:
        url, name = data["attachments"][0]["upload_url"], data["attachments"][0]["upload_filename"]
    except (KeyError, IndexError, TypeError):
        return None
    return (url, name) if isinstance(url, str) and isinstance(name, str) else None


def ask_for_slot(cid, file):
    status, data = api("POST", f"/channels/{cid}/attachments", {"files": [file]}, timeout=30)
    slot = slot_in(data)
    if status != 200 or not slot:
        raise refused(status, data)
    return slot


def send(cid, video, name, title, who):
    if who != this_account():
        raise Failed(SWITCHED)
    if video.changed():
        raise Failed(CHANGED)
    file = {"id": "0", "filename": name, "file_size": video.size, "is_clip": False}
    if video.size > EVERYONE:
        ask_for_slot(cid, file)
    slot = ask_for_slot(cid, dict(file, is_clip=True, original_content_type="video/mp4"))
    if video.size > SLOW:
        notify("Uploading your clip. It shows in the channel when it's done.")
    try:
        upload(slot[0], video.path, video.size, through=video.through)
    except OSError as error:
        code = f" {error.code}" if isinstance(error, urllib.error.HTTPError) else ""
        log.warning("ClipUpload: the upload failed: %s%s", what(error), code)
        raise Failed(
            CHANGED_LATE if video.changed() else "The clip wasn't sent: its upload failed. Try again."
        ) from error
    attachment = {
        "id": "0",
        "filename": name,
        "uploaded_filename": slot[1],
        "is_clip": True,
        "clip_created_at": video.date.strftime("%Y-%m-%dT%H:%M:%S.") + f"{video.date.microsecond // 1000:03}Z",
        "clip_participant_ids": [],
        "title": title,
    }
    message = {
        "content": "",
        "channel_id": cid,
        "type": 0,
        "flags": 0,
        "nonce": new_id(),
        "sticker_ids": [],
        "attachments": [attachment],
    }
    status, data = api("POST", f"/channels/{cid}/messages", message, timeout=60)
    if not status:
        raise Failed("Discord didn't answer. Look in the channel before you send the clip again.")
    if not 200 <= status < 300:
        raise refused(status, data)
