# SPDX-License-Identifier: GPL-3.0-or-later
"""Names from other people in oncord's lines, notices and questions."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
os.environ["XDG_CONFIG_HOME"] = os.environ["ONCORD_DATA_DIR"] = tempfile.mkdtemp(prefix="oncord-test-")
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"

import oncord  # noqa: F401  # isort: skip
import chat_rows
import desktop
import dialogs
import oncord_native
import paths
import profile_lines

EVIL = "a\x00b\x7fc\x85d\te\nf" + json.loads('"\\ud800"') + "g"


def test_lines():
    file = chat_rows.ChatFile("texts-test")
    file.option("who", EVIL)
    file.set("1", EVIL + "\x1fnext\x1e\v\f.")
    file.write()
    assert file.path.read_text(encoding="utf-8") == "@who\ta b c d e f g\n1\ta b c d e f g\x1fnext\x1e\v\f.\n"
    assert oncord_native.clean(EVIL) == "a b c d e f g"
    assert profile_lines.item(EVIL + "\x1fh").split("\x1f")[0] == "a b c d e f g h"


def said(text):
    """As a notice in Discord, in a dialog and on the desktop."""
    oncord_native.NOTICES_ACTIVE.parent.mkdir(parents=True, exist_ok=True)
    oncord_native.NOTICES_ACTIVE.write_text(f"{os.getpid()} seconds\n", encoding="utf-8")
    assert oncord_native.notice("oncord", text)
    notice = oncord_native.NOTICES.read_text(encoding="utf-8").splitlines()[-1].split("\t")[1]
    (paths.config_dir() / "native-dialog-active").write_text(f"{os.getpid()}\n", encoding="utf-8")
    assert dialogs.show("X", text, rows=[("", text)], buttons=[(text, "do it")])
    lines = [x.split("\t") for x in (paths.config_dir() / dialogs.FILE).read_text(encoding="utf-8").splitlines()]
    in_dialog = {x[0]: x for x in lines}
    shown, real = [], (desktop.shutil.which, desktop._start_quietly, desktop.os)
    desktop.shutil.which = lambda name: name if name == "notify-send" else None
    desktop._start_quietly = lambda cmd, **_more: shown.append(cmd[-1])
    try:
        if os.name != "nt":
            assert desktop.desktop_notify(text)
    finally:
        desktop.shutil.which, desktop._start_quietly = real[:2]
    assert {notice, in_dialog["title"][1], in_dialog["button"][1], in_dialog["row"][2], *shown} == {notice}
    return notice


def test_names_in_sentences():
    for mark in "\u202e\u202d\u2066\u2067\u2068\u2069\u200e\u200f\u061c\u200b\u2060\ufeff\u3164\U000e0041":
        assert said(f"bob{mark} unfriended you.") == "bob unfriended you.", hex(ord(mark))
    shalom, marhaba = "\u05e9\u05dc\u05d5\u05dd", "\u0645\u0631\u062d\u0628\u0627"
    assert said(f"{shalom} 5 {shalom} unfriended you.") == f"\u2068{shalom} 5 {shalom}\u2069 unfriended you."
    assert said(f"{marhaba} and bob") == f"\u2068{marhaba}\u2069 and bob"
    assert said(said(f"{marhaba} and bob")) == f"\u2068{marhaba}\u2069 and bob", "twice is once"
    for name in (
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",  # a family is one emoji by its joiners
        "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",  # England's flag
        "\u2764\ufe0f",
        "Zo\u00eb \u5f20\u4f1f",
    ):
        assert said(f"{name} left") == f"{name} left", ascii(name)
    persian = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
    assert said(persian) == f"\u2068{persian}\u2069"


if __name__ == "__main__":
    test_lines()
    test_names_in_sentences()
    print("texts ok")
