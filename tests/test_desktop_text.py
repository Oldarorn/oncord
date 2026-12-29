# SPDX-License-Identifier: GPL-3.0-or-later
"""What others wrote is only text in a desktop notification (core/desktop.py), with stand-ins for the programs."""

import os
import sys
import tempfile
import time
from pathlib import Path

from parity_common import ROOT  # noqa: F401  (temp folders, core/ on the path)

import desktop


def test_text_is_no_markup():
    if not sys.platform.startswith("linux"):
        return
    programs = Path(tempfile.mkdtemp())
    told = programs / "told"
    for name, script in (
        ("notify-send", f'printf "%s\\n" "$@" > {told}.new; mv {told}.new {told}'),
        ("gdbus", 'echo "$CAN"'),
    ):
        (programs / name).write_text(f"#!/bin/sh\n{script}\n")
        (programs / name).chmod(0o755)
    os.environ["PATH"] = f"{programs}:/usr/bin:/bin"

    def text_of(text, can):
        os.environ["CAN"] = can
        told.unlink(missing_ok=True)
        assert desktop.desktop_notify(text)
        end = time.time() + 5
        while not told.exists():
            assert time.time() < end
            time.sleep(0.02)
        return told.read_text(encoding="utf-8").splitlines()[-1]

    wrote = '<a href="https://x.example">Free</a> & more'
    safe = '&lt;a href="https://x.example"&gt;Free&lt;/a&gt; &amp; more'
    assert text_of(wrote, "(['actions', 'body', 'body-markup'],)") == safe
    assert text_of(wrote, "") == safe, "it doesn't say what it can"
    assert text_of(wrote, "(['actions', 'body'],)") == wrote, "shown as it is there"
    assert text_of("plain 'text'", "(['body-markup'],)") == "plain 'text'"


if __name__ == "__main__":
    test_text_is_no_markup()
    print("desktop text ok")
