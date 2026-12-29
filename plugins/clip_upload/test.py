# SPDX-License-Identifier: GPL-3.0-or-later
"""ClipUpload with made-up videos, a made-up picker and a made-up Discord. No window, no network."""

import hashlib
import importlib.util
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tests"))
from helpers import FakeApi, wait_until

from parity_common import ME, P, notes, turn_on

import account
import gateway
import logins
import oncord
import oncord_guilds
import plugin_tools

N = "ClipUpload"
cu = P[N]
HERE = pathlib.Path(tempfile.mkdtemp(prefix="oncord-test-"))
SLOTS, SEND = "/channels/30/attachments", "/channels/30/messages"
URL = "https://storage.example/x"
WHEN = 1_700_000_000_123_000_000
UUID = "a1c8529933464db888f083f57a75a5ef"
MARK = b"uuid" + bytes.fromhex(UUID)


def box(name, *inside, size=None):
    body = b"".join(inside)
    return (8 + len(body) if size is None else size).to_bytes(4, "big") + name + body


def track(kind, *more):
    return box(b"trak", box(b"tkhd", bytes(84)), box(b"mdia", box(b"hdlr", bytes(8), kind, bytes(13))), *more)


FTYP = box(b"ftyp", b"isom", bytes(4), b"isommp42")
PLACE = box(b"udta", box(b"\xa9xyz", b"+35.0000+033.0000/"), box(b"\xa9mak", b"Camera"))
APPLE = box(b"meta", b"com.apple.quicktime.location")
MOOV = box(b"moov", box(b"mvhd", bytes(100)), track(b"vide", PLACE), track(b"soun"), PLACE, APPLE)
MDAT = box(b"mdat", b"picture" * 500)
GOOD = FTYP + MOOV + MDAT


def video(data=GOOD, name="My holiday.mp4"):
    path = HERE / name
    path.write_bytes(data)
    os.utime(path, ns=(WHEN, WHEN))
    return path


picked, shown, puts = [], [], []
CHANNELS = [{"id": "30", "type": 0, "name": "videos"}, {"id": "32", "type": 11, "name": "a thread"}]
SERVER = {"id": "6", "name": "My server", "premium_tier": 0, "channels": CHANNELS, "roles": []}
oncord_guilds.on_dispatch("GUILD_CREATE", SERVER)
cu.file_picker.pick = lambda title, ending, about: None if picked == [None] else list(picked)
dialog_works = True
cu.dialogs.show = lambda *args, **more: shown.append((args, more)) or dialog_works
broken = None


class Stored:
    read = lambda self, _most: b""  # noqa: E731
    __enter__ = lambda self: self  # noqa: E731
    __exit__ = lambda *_: None  # noqa: E731


def open_url(req, timeout, follow):
    if broken:
        raise broken
    data = b""
    while block := req.data.read(777):
        data += block
    puts.append((req.get_method(), req.full_url, data, {k.lower(): v for k, v in req.header_items()}))
    return Stored()


plugin_tools.web.open_url = open_url


def new_api(slot=None, sent=(200, {"id": "9"})):
    slot = slot or (200, {"attachments": [{"id": 0, "upload_url": URL, "upload_filename": "a/b.mp4"}]})
    cu.api = FakeApi({("POST", SLOTS): slot, ("POST", SEND): sent})
    for kept in (puts, shown, notes):
        kept.clear()


def ask(path=None, cid="30"):
    """Picks a video. Returns the notice, or None if the question came."""
    picked[:] = [path or video()]
    before = len(shown)
    cu.on_command(f"pick {cid}")
    wait_until(lambda: len(shown) > before or notes)
    if not notes:
        wait_until(lambda: cu.question)
    return notes[-1] if notes else None


def yes(calls=2):
    cu.on_command(shown[-1][1]["buttons"][0][1])
    wait_until(lambda: notes or len(cu.api.calls) == calls)


def told(calls):
    yes(-1)
    assert len(cu.api.calls) == calls, "one try"
    return notes[-1]


def names(data):
    out, at = [], 0
    while at < len(data):
        size = int.from_bytes(data[at : at + 4], "big")
        out.append((data[at + 4 : at + 8], data[at + 8 : at + size]))
        at += size
    assert at == len(data)
    return out


def test_sent():
    new_api()
    path = video()
    before = hashlib.sha256(path.read_bytes()).digest(), path.stat().st_mtime_ns
    assert ask(path) is None and not cu.api.calls and not puts, "nothing leaves before the yes"
    (name, title, _), more = shown[-1]
    assert (name, title) == (N, "Send this video as a clip?") and more["once"]
    fields = dict(more["fields"])
    assert (
        fields["To"] == "#videos in My server"
        and fields["Title"] == "My holiday"
        and fields["Date"][:8] == "2023-11-"
        and "Extra data" not in fields
    )
    assert more["buttons"][1] == ("Cancel", ""), "it sends no command"
    yes()
    ((method, url, data, headers),) = puts
    assert (method, url) == ("PUT", URL) and "authorization" not in headers
    assert headers["content-length"] == str(len(data))
    assert cu.api.calls[0] == ("POST", SLOTS, {"files": [{
        "id": "0", "filename": "My holiday.mp4", "file_size": len(data), "is_clip": True,
        "original_content_type": "video/mp4"}]})  # fmt: skip
    body = cu.api.calls[1][2]
    assert body.pop("nonce").isdigit()
    assert body == {"content": "", "channel_id": "30", "type": 0, "flags": 0, "sticker_ids": [], "attachments": [{
        "id": "0", "filename": "My holiday.mp4", "uploaded_filename": "a/b.mp4", "is_clip": True,
        "clip_created_at": "2023-11-14T22:13:20.123Z", "clip_participant_ids": [], "title": "My holiday"}]}  # fmt: skip
    assert len(data) == len(GOOD) + 24 and data.endswith(MARK) and data[-24:-20] == b"\0\0\0\x18"
    assert (hashlib.sha256(path.read_bytes()).digest(), path.stat().st_mtime_ns) == before, "the file stays as it was"
    cu.on_command(shown[-1][1]["buttons"][0][1])
    assert len(cu.api.calls) == 2 and not notes, "a second click does nothing"


def sent_as(data):
    v = cu.Video(video(data))
    with v.path.open("rb") as f:
        out, body = b"", v.through(f)
        while block := body.read(100):
            out += block
    assert len(out) == v.size
    return out


def test_what_is_sent():
    out = sent_as(GOOD)
    for gone in (b"+35", b"Camera", b"com.apple", b"udta", b"meta", b"xyz"):
        assert gone in GOOD and gone not in out, gone
    assert out[-24 - len(MDAT) : -24] == MDAT, "the picture and sound are where they were"
    assert [n for n, _ in names(out)] == [b"ftyp", b"moov", b"mdat", b"uuid"]
    assert [n for n, _ in names(names(out)[1][1])] == [b"mvhd", b"trak", b"trak", b"free", b"free"]
    # a real clip: its details name people and a game
    clip = GOOD + box(b"uuid", MARK[4:], b'{"users":["123456"]}')
    out = sent_as(clip)
    assert b"123456" not in out and out.count(MARK) == 1 and [n for n, _ in names(out)][-2:] == [b"free", b"uuid"]
    assert sent_as(GOOD + MARK) == sent_as(GOOD + MARK + b"rest") == sent_as(GOOD), "an old mark without a length"
    # a last box that goes on to the end of the file gets its length, or it would swallow the mark
    assert sent_as(FTYP + MOOV + box(b"mdat", MDAT[8:], size=0)) == sent_as(GOOD)
    long = box(b"mdat", (16 + 50).to_bytes(8, "big"), b"x" * 50, size=1)
    assert sent_as(FTYP + MOOV + long)[-24 - 66 : -24] == long, "a length of 8 bytes"


def test_not_videos():
    def why(data, name="My holiday.mp4"):
        new_api()
        got = ask(video(data, name))
        assert got and not shown and not cu.api.calls, name
        return got

    for data in (b"", b"abc", b"GIF89a" + bytes(500), b"\x1aE\xdf\xa3" + bytes(99), MOOV + MDAT, b"<html>" * 50):
        assert why(data) == cu.NOT_MP4, data[:9]
    assert "MOV" in why(FTYP.replace(b"ftypisom", b"ftypqt  ") + MOOV + MDAT)
    assert "no video" in why(FTYP + box(b"moov", track(b"soun")) + MDAT, "song.mp4")
    for data in (
        GOOD[:-1],
        FTYP + MDAT,
        FTYP + MOOV,
        FTYP + box(b"moov", box(b"trak", size=900)) + MDAT,
        GOOD + b"\0\0",
    ):
        assert why(data) == cu.DAMAGED
    dice = random.Random(4)
    for _ in range(500):
        bad = bytearray(GOOD)
        for _ in range(dice.choice((1, 4, 30))):
            bad[dice.randrange(len(FTYP + MOOV) + 8)] = dice.randrange(256)
        try:
            assert sent_as(bytes(bad)).endswith(MARK)
        except cu.Failed:
            pass
    new_api()
    assert "can't be read" in ask(HERE / "gone.mp4") and not cu.api.calls
    new_api()
    picked[:] = [None]
    cu.on_command("pick 30")
    wait_until(lambda: notes == [cu.NO_WINDOW])


def big(size):
    path = video(FTYP + MOOV + box(b"mdat", size=size - 24 - len(FTYP + MOOV)), "big.mp4")
    os.truncate(path, size - 24)  # nothing but a hole, so it takes no room
    return path


def test_limit():
    mb = 1024 * 1024

    def refused_here(size, cid="30"):
        new_api()
        return "too large" in (ask(big(size), cid) or "")

    def tier(level, **more):
        oncord_guilds.on_dispatch("GUILD_UPDATE", {"id": "6", "name": "My server", "premium_tier": level, **more})

    try:
        for kind, most in ((0, 20), (3, 50)):
            account.profiles[ME] = {"id": ME, "premium_type": kind}
            assert not refused_here(most * mb) and refused_here(most * mb + 1), kind
            assert notes[-1] == f"That video is too large. You can send up to {most} MB here. Nothing was sent."
        for level in (1, 2, 3):
            tier(level)
            assert not refused_here(800 * mb), "Discord decides"
        tier(0)
        assert refused_here(60 * mb)
        oncord_guilds.on_dispatch(
            "READY", {"user": {"id": ME}, "guilds": [{"id": "8"}, SERVER], "private_channels": []}
        )
        oncord_guilds.on_send(37, {"subscriptions": {"8": {"channels": {"81": [[0, 99]]}}}})
        assert not refused_here(60 * mb, "81"), "how boosted it is isn't known"
        assert not refused_here(60 * mb, "9999"), "nor which channel it is"
        for kind in (1, 2, None, 99):
            account.profiles[ME] = {"id": ME, "premium_type": kind}
            assert not refused_here(2000 * mb), kind
        # Nitro starts and ends while Discord runs
        account.on_ready({"user": {"id": ME, "premium_type": 0}})
        assert refused_here(21 * mb)
        gateway._dispatch("USER_UPDATE", {"id": ME, "premium_type": 2})
        assert not refused_here(21 * mb)
        gateway._dispatch("USER_UPDATE", {"id": ME, "username": "x"})
        gateway._dispatch("USER_UPDATE", {"id": "43", "premium_type": 0})
        assert not refused_here(21 * mb), "that says nothing about yours"
        gateway._dispatch("USER_UPDATE", {"id": ME, "premium_type": 0})
        assert refused_here(21 * mb)
    finally:
        account.profiles.clear()
        account.yours.clear()


def test_label_never_raises_the_limit():
    """Above 20 MB Discord first says whether an ordinary file of that size may go there."""
    size = 20 * 1024 * 1024

    def slots(_method, _path, body):
        (file,) = body["files"]
        if not file["is_clip"] and file["file_size"] > size + 5:
            return 400, {"code": 40005}
        return 200, {"attachments": [{"upload_url": URL, "upload_filename": "a/b.mp4"}]}

    for more, labels in ((0, [True]), (1, [False, True]), (6, [False])):
        new_api(slot=slots)
        cu.api.routes["POST", SLOTS] = slots
        assert ask(big(size + more)) is None
        real, cu.upload = cu.upload, lambda *args, **more: puts.append(args)
        try:
            cu.on_command(shown[-1][1]["buttons"][0][1])
            wait_until(lambda: any("too large" in n for n in notes) or any(c[1] == SEND for c in cu.api.calls))
        finally:
            cu.upload = real
        asked = [c[2]["files"][0] for c in cu.api.calls if c[1] == SLOTS]
        assert [f["is_clip"] for f in asked] == labels and {f["file_size"] for f in asked} == {size + more}
        assert "original_content_type" not in asked[0] or asked[0]["is_clip"]
        assert len(puts) == (labels[-1] is True)


GPS = b"GPS(33.0000,35.0000,19)"


def film(kind, name, *more, stbl=(), minf=()):
    head = box(b"hdlr", bytes(8), kind, bytes(12), name, b"\0")
    return box(b"trak", box(b"mdia", box(b"minf", box(b"stbl", *stbl), *minf), head), *more)


def test_notes():
    video_entry = box(b"avc1", bytes(42), GPS.ljust(32, b"\0"), bytes(4), box(b"avcC", b"needed"), box(b"uuid", GPS))
    sound = box(b"mp4a", bytes(28), box(b"esds", b"needed"), box(b"udta", GPS))
    old_sound = box(b"mp4a", bytes(8), b"\0\1", bytes(34), box(b"esds", b"needed"), box(b"udta", GPS), bytes(4))
    times = b"\xe0\0\0\1" * 2
    fine = track(b"vide")
    for what, moov, rest in (
        ("camera in the name", [film(b"vide", GPS)], b""),
        ("encoder", [film(b"vide", b"", stbl=[box(b"stsd", bytes(8), video_entry)])], b""),
        ("sound", [fine, film(b"soun", b"", stbl=[box(b"stsd", bytes(8), sound)])], b""),
        ("older sound", [fine, film(b"soun", b"", stbl=[box(b"stsd", bytes(8), old_sound)])], b""),
        ("maker's box", [fine, box(b"gps ", GPS)], b""),
        ("in minf", [film(b"vide", b"", minf=[box(b"udta", GPS)])], b""),
        (
            "other file",
            [film(b"vide", b"", minf=[box(b"dinf", box(b"dref", bytes(8), box(b"alis", bytes(4), GPS)))])],
            b"",
        ),
        ("free", [fine, box(b"free", GPS)], box(b"free", GPS) + box(b"skip", GPS) + box(b"sefd", GPS)),
        ("parts", [fine], box(b"moof", box(b"meta", GPS), box(b"traf", box(b"udta", GPS), box(b"tfhd", b"needed")))),
        ("times", [box(b"mvhd", bytes(4), times, b"needed"), film(b"vide", b"", box(b"tkhd", bytes(4), times))], b""),
        ("long times", [box(b"mvhd", b"\1\0\0\0", times * 2, b"needed"), fine], b""),
    ):
        data = FTYP + box(b"moov", *moov) + rest + MDAT
        out = sent_as(data)
        assert GPS in data or times in data
        assert GPS not in out and times[:4] not in out and out.count(b"needed") == data.count(b"needed"), what
        assert len(out) == len(data) + 24 and out[len(data) - len(MDAT) : -24] == MDAT, what
    for kind in (b"text", b"sbtl", b"subt", b"tmcd", b"meta"):
        new_api()
        assert ask(video(FTYP + box(b"moov", fine, film(kind, b"DJI.Subtitle")) + MDAT)) is None
        assert dict(shown[-1][1]["fields"])["Extra data"] == "Stays in, and may show where it was filmed", kind
    assert cu.Video(video(FTYP + box(b"moov", fine, box(b"trak", box(b"mdia"))) + MDAT)).more, "it doesn't say its kind"


def test_odd_files():
    deep = b""
    for _ in range(5000):
        deep = box(b"trak", deep)
    nested = b""
    for _ in range(40):
        nested = box(b"moov", box(b"trak", nested))
    for inside in (deep, nested):
        data = FTYP + box(b"moov", track(b"vide"), inside) + MDAT
        assert len(sent_as(data)) == len(data) + 24
        assert [n for n, _ in names(names(sent_as(data))[1][1])] in ([b"trak", b"trak"], [b"trak", b"free"])
    began = time.process_time()
    v = cu.Video(video(FTYP + MOOV + box(b"udta", b"x") * 90000 + box(b"mdat", bytes(1 << 20))))
    with v.path.open("rb") as f:
        body = v.through(f)
        while data := body.read(8192):
            last = data
    assert last.endswith(MARK) and time.process_time() - began < 20
    new_api()
    assert ask(video(FTYP + MOOV + box(b"free") * (cu.MOST_BOXES + 1) + MDAT)) == cu.DAMAGED


def test_where():
    dm = {"id": "50", "type": 1, "recipients": [{"id": "9", "username": "suki", "global_name": "Suki"}]}
    group = {"id": "51", "type": 3, "name": None, "recipients": [{"id": "8", "username": "otto"}, *dm["recipients"]]}
    for c in (dm, group, dict(group, id="52", name="Picnic")):
        oncord_guilds.on_dispatch("CHANNEL_CREATE", c)
    for cid, says in (
        ("30", "#videos in My server"),
        ("32", "a thread in My server"),
        ("50", "Suki"),
        ("51", "otto, Suki"),
        ("52", "Picnic"),
        ("9998", "The chat where you clicked"),
    ):
        new_api()
        assert ask(cid=cid) is None and shown[-1][1]["fields"][0] == ("To", says), shown[-1]
    # one window at a time, and the click that finds it open says so
    real, gate = cu.file_picker.pick, threading.Event()
    core = importlib.util.spec_from_file_location("a_picker", cu.file_picker.__file__)
    picker = importlib.util.module_from_spec(core)
    core.loader.exec_module(picker)
    picker._ask_linux = picker._ask_windows = picker._ask_mac = lambda *_: (gate.wait(5), [os.fsencode(video())])[1]
    before, cu.file_picker = cu.file_picker, picker
    try:
        new_api()
        cu.on_command("pick 30")
        wait_until(picker.is_open)
        cu.on_command("pick 50")
        wait_until(lambda: notes == [cu.BUSY])
        gate.set()
        wait_until(lambda: shown)
        assert shown[-1][1]["fields"][0] == ("To", "#videos in My server")
    finally:
        cu.file_picker = before
    assert cu.file_picker.pick is real


def test_title():
    for name, title in (("a" * 80, "a" * 80), ("b" * 81, "b" * 79 + "\u2026"), ("two  words", "two words")):
        new_api()
        assert ask(video(name=name + ".mp4")) is None
        assert dict(shown[-1][1]["fields"])["Title"] == title
        yes()
        assert cu.api.calls[-1][2]["attachments"][0]["title"] == title, "what was shown is what is sent"


def test_reads_bit_by_bit():
    v, most = cu.Video(big(9 * 1024 * 1024)), []

    class File:
        def __init__(self, f):
            self.fileno, self.f = f.fileno, f

        def read(self, n):
            most.append(n)
            return self.f.read(n)

    with v.path.open("rb") as f:
        body = v.through(File(f))
        while body.read(8192):
            pass
    assert max(most) == 8192 and len(most) > 1000


def test_refused():
    for answer, says in (
        ((400, {"code": 50174, "message": "x"}), "H.264 video and AAC"),
        ((400, {"code": 40005, "message": "x"}), "too large for your account"),
        ((413, None), "too large for your account"),
        ((403, {"code": 50013, "message": "Missing Permissions"}), "can't send files in this channel"),
        ((403, {"code": 50001, "message": "Missing Access"}), "can't send files in this channel"),
        ((429, {"oncord": True, "retry_after": 40}), "Too many requests"),
        ((429, {"retry_after": 3}), "wait a little"),
        ((400, {"message": "Invalid Form Body"}), "said 400: Invalid Form Body"),
        ((500, "<html>"), "said 500."),
        ((200, None), "said 200."),
        ((200, {"attachments": []}), "said 200."),
        ((200, {"attachments": [None]}), "said 200."),
        ((200, {"attachments": [{"upload_url": 5, "upload_filename": "x"}]}), "said 200."),
        ((0, None), "didn't answer. Try again"),
    ):
        new_api(slot=answer)
        ask()
        got = told(1)
        assert got.startswith("The clip wasn't sent. ") and says in got and not puts, (answer, got, puts)
        if answer[0] >= 400:
            new_api(sent=answer)
            ask()
            assert says in told(2), answer
    new_api(sent=(0, None))
    ask()
    assert "Look in the channel" in told(2), "it may have worked"
    new_api(slot=(200, {"attachments": [{"upload_url": "https://discord.com/x", "upload_filename": "x"}]}))
    ask()
    assert "upload failed" in told(1) and not puts, "never to Discord itself"


def test_upload_fails():
    global broken
    for error in (OSError("no network"), plugin_tools.urllib.error.HTTPError(URL, 403, "no", {}, None)):
        broken = error
        new_api()
        ask()
        assert "upload failed" in told(1), "no message without its file"
    broken = None
    new_api()
    ask()
    real, cu.upload = cu.upload, None
    cu.upload = lambda url, path, size, through: (path.write_bytes(b"other"), through(path.open("rb")))
    assert told(1) == cu.CHANGED_LATE and "Nothing was sent" not in cu.CHANGED_LATE
    cu.upload = real
    new_api()
    ask()
    video(GOOD + box(b"free"))
    assert told(0) == cu.CHANGED
    new_api()
    ask()
    video().unlink()
    assert told(0) == cu.CHANGED


def test_two_accounts():
    who, real = ["42"], cu.this_account
    cu.this_account = lambda: who[0]
    try:
        account.profiles.update({"42": {"premium_type": 0}, "43": {"premium_type": 2}})
        new_api()
        assert "up to 20 MB" in ask(big(30 * 1024 * 1024))
        who[0] = "43"
        new_api()
        assert ask(big(30 * 1024 * 1024)) is None, "each has its own limit"
        who[0] = "42"
        assert told(0) == cu.SWITCHED
        who[0] = None
        new_api()
        assert ask() == cu.UNSURE and not shown
    finally:
        cu.this_account = real
        account.profiles.clear()
    # the login of the click stays with it
    account.yours.update(("42", "43"))
    seen, before = set(), logins.account_of
    logins.account_of = {"a": "42", "b": "43"}.get
    real, cu.send = cu.send, lambda *args: seen.add((args[-1], cu.this_account()))
    try:
        for login in ("a", "b"):
            new_api()
            with logins.using(login):
                assert ask() is None
                cu.on_command(shown[-1][1]["buttons"][0][1])
        wait_until(lambda: seen == {("42", "42"), ("43", "43")})
    finally:
        cu.send, logins.account_of = real, before
        account.yours.clear()


def test_question():
    global dialog_works
    dialog_works = False
    new_api()
    picked[:] = [video()]
    cu.on_command("pick 30")
    wait_until(lambda: notes)
    assert "Nothing was sent" in notes[-1] and not cu.question and not cu.api.calls
    dialog_works = True
    new_api()
    ask()
    old = shown[-1][1]["buttons"][0][1]
    ask()
    for bad in (None, "", "pick", "pick x", "pick 1 2", "send", "send 0", "send x", old, "pick \u0663"):
        cu.on_command(bad)
    assert not cu.api.calls and len(shown) == 2


def test_other_name():
    turn_on(N, "AnonymiseFileNames")
    new_api()
    ask()
    yes()
    (file,), (sent,) = cu.api.calls[0][2]["files"], cu.api.calls[1][2]["attachments"]
    assert "holiday" not in repr(cu.api.calls) and file["filename"] == sent["filename"] == sent["title"] + ".mp4"
    turn_on(N)


def test_real_video():
    """ffmpeg still reads all of what is sent, and says that no notes are left."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return print("no ffmpeg: not tested with a real video")
    kinds = [[], ["-movflags", "+faststart"], ["-movflags", "frag_keyframe+empty_moov"]]
    for i, (codec, flags) in enumerate((codec, flags) for codec in ("mpeg4", "libx264", "libx265") for flags in kinds):
        path, out = HERE / f"real{i}.mp4", HERE / "sent.mp4"
        made = "ffmpeg -v error -y -f lavfi -i testsrc=d=1:s=64x64 -f lavfi -i sine=d=1 -metadata title=secret".split()
        made += ["-metadata", "location=+35+033/", "-metadata", "creation_time=2024-05-06T07:08:09Z"]
        made += ["-metadata:s:v", "handler_name=GoPro AVC", "-c:v", codec, "-c:a", "aac", *flags, str(path)]
        if subprocess.run(made, stderr=subprocess.DEVNULL).returncode:
            print(f"this ffmpeg has no {codec}: not tested with it")
            continue
        assert b"secret" in path.read_bytes()
        out.write_bytes(sent_as(path.read_bytes()))
        assert b"secret" not in out.read_bytes() and b"+35+033" not in out.read_bytes()

        def decoded(file):
            cmd = ["ffmpeg", "-v", "error", "-i", str(file), "-map", "0", "-f", "framemd5", "-"]
            done = subprocess.run(cmd, capture_output=True, text=True)
            assert not done.stderr, done.stderr
            return done.stdout

        assert decoded(path) == decoded(out), "each picture, sound and time"
        left = subprocess.run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", str(out)], capture_output=True
        )
        assert b"creation_time" not in left.stdout and b"GoPro" not in left.stdout, left.stdout


if __name__ == "__main__":
    turn_on(N)
    assert oncord.restart_needed(N) is False and not getattr(cu, "ENABLED_BY_DEFAULT", False)
    test_sent()
    test_what_is_sent()
    test_not_videos()
    test_limit()
    test_label_never_raises_the_limit()
    test_notes()
    test_odd_files()
    test_where()
    test_title()
    test_reads_bit_by_bit()
    test_refused()
    test_upload_fails()
    test_two_accounts()
    test_question()
    test_other_name()
    test_real_video()
    shutil.rmtree(HERE, ignore_errors=True)
    print("ClipUpload ok")
