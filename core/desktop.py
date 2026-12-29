# SPDX-License-Identifier: GPL-3.0-or-later

import atexit
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import threading

from host import log_line
from texts import settled


def open_path(target):
    target = str(target)
    if os.name == "nt":
        os.startfile(target)
    else:
        subprocess.Popen(
            ["open" if sys.platform == "darwin" else "xdg-open", target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _start_quietly(cmd, **more):
    quiet = subprocess.DEVNULL
    subprocess.Popen(cmd, stdin=quiet, stdout=quiet, stderr=quiet, **more)


def edit_text(path):
    path = str(path)
    if os.name != "nt":
        cmd = ["open", "-t", path] if sys.platform == "darwin" else ["xdg-open", path]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return
    try:
        os.startfile(path, "edit")
    except OSError:
        subprocess.Popen(["notepad.exe", path])


# A toast needs a registered app id; every Windows has PowerShell's own. The texts come in as environment variables,
# so they can't inject anything into the script.
_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:ONCORD_TOAST_TITLE))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:ONCORD_TOAST_TEXT))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


_BUS = "org.freedesktop.Notifications"
_ASK = (
    ("gdbus", "call", "--session", "--timeout=5", f"--dest={_BUS}", "--object-path=/org/freedesktop/Notifications")
    + (f"--method={_BUS}.GetCapabilities",),
    ("busctl", "--user", "--timeout=5", "call", _BUS, "/org/freedesktop/Notifications", _BUS, "GetCapabilities"),
)


def _said_by(cmd):
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _capabilities():
    """What the desktop's notifications can do. Empty if it doesn't say."""
    ask = next((a for a in _ASK if shutil.which(a[0])), None)
    return re.findall(r"['\"]([\w-]+)['\"]", _said_by(ask)) if ask else []


def buttons_work():
    """Would desktop_notify's action show as a button?"""
    if not sys.platform.startswith("linux") or not shutil.which("notify-send"):
        return False
    return "actions" in _capabilities() and "--action" in _said_by(("notify-send", "--help"))


def _notify_send(title, text, *options):
    """Most desktops read <b> and links in the text, and what others wrote is never that."""
    if re.search("[<&]", text):
        can = _capabilities()
        text = html.escape(text, quote=False) if "body-markup" in can or not can else text
    return ["notify-send", "-a", "oncord", *options, "--", title, text]


def desktop_notify(text, title="oncord", action=None, seconds=0):
    """Doesn't wait. action: (label, function) for a button, on Linux only. seconds: also only there, 0 for the
    desktop's own time."""
    title, plain = settled(title), settled(re.sub(r"[*`]", "", text))
    if action and os.name != "nt" and shutil.which("notify-send"):
        threading.Thread(
            target=_notify_send_action, args=(title, plain, action), daemon=True, name="oncord-notify"
        ).start()
        return True
    try:
        if os.name == "nt":
            ps = shutil.which("powershell") or os.path.join(
                os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
            )
            env = dict(os.environ, ONCORD_TOAST_TITLE=title, ONCORD_TOAST_TEXT=plain)
            _start_quietly(
                [
                    ps,
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _TOAST_PS,
                ],
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        elif shutil.which("notify-send"):
            stay = ["-t", str(int(seconds * 1000))] if seconds else []

            def show():
                _start_quietly(_notify_send(title, plain, *stay))

            if re.search("[<&]", plain):  # it asks the desktop first, which can take a while
                threading.Thread(target=show, daemon=True, name="oncord-notify").start()
            else:
                show()
        elif shutil.which("osascript"):
            # passed as arguments, never put into the script. After a first one without a "-", none counts as an option
            _start_quietly(
                [
                    "osascript",
                    "-e",
                    "on run {first, body, heading}",
                    "-e",
                    "display notification body with title heading",
                    "-e",
                    "end run",
                    "oncord",
                    plain,
                    title,
                ]
            )
        else:
            return False
        return True
    except OSError:
        return False


_open = []  # notify-send processes whose notification still has its button


@atexit.register
def _close_open():
    """Nobody would answer their buttons any more."""
    for p in list(_open):
        p.send_signal(signal.SIGINT)


def _notify_send_action(title, plain, action):
    """Blocks until the notification closes. libnotify before 0.7.10 has no --action."""
    label, run = action
    try:
        p = subprocess.Popen(
            _notify_send(title, plain, "--wait", "--action", f"go={label}"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        _open.append(p)
        try:
            said = p.communicate()[0]
        finally:
            _open.remove(p)
        if p.returncode == 0:
            if said.strip() == "go":
                run()
            return
        if p.returncode < 0:
            return
    except OSError:
        pass
    _start_quietly(_notify_send(title, plain))


def copy_text(text):
    """True if it worked; Linux needs wl-copy, xclip or xsel."""
    text = str(text)
    try:
        if sys.platform == "win32":
            return _copy_windows(text)
        if sys.platform == "darwin":
            cmds = [["pbcopy"]]
        else:
            cmds = []
            if os.environ.get("WAYLAND_DISPLAY"):
                cmds.append(["wl-copy"])
            if os.environ.get("DISPLAY"):
                cmds += [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
        for cmd in cmds:
            if shutil.which(cmd[0]):
                done = subprocess.run(
                    cmd, input=text.encode("utf-8"), timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                if done.returncode == 0:
                    return True
    except Exception as e:
        log_line(f"clipboard: {type(e).__name__}")
    return False


def paste_text(most):
    """What is in the clipboard, at most that many letters: "" if it's no text, None if it can't be read. Linux needs
    wl-paste, xclip or xsel."""
    try:
        if sys.platform == "win32":
            return _paste_windows(most)
        if sys.platform == "darwin":
            cmds = [["pbpaste"]]
        else:
            cmds = []
            if os.environ.get("WAYLAND_DISPLAY"):
                cmds.append(["wl-paste", "--no-newline", "--type", "text"])
            if os.environ.get("DISPLAY"):
                cmds += [["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"]]
        found = None
        for cmd in cmds:
            if not shutil.which(cmd[0]):
                continue
            quiet = subprocess.DEVNULL
            with subprocess.Popen(cmd, stdin=quiet, stdout=subprocess.PIPE, stderr=quiet) as p:
                end = threading.Timer(5, p.kill)
                end.start()
                try:
                    found = p.stdout.read(most * 4).decode("utf-8", "replace")[:most]
                finally:
                    end.cancel()
                    p.kill()  # it may have much more
            if found:
                return found
        return found
    except Exception as e:
        log_line(f"clipboard: {type(e).__name__}")
    return None


def _paste_windows(most):
    import ctypes
    from ctypes import wintypes

    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    u.GetClipboardData.restype = wintypes.HANDLE
    u.GetClipboardData.argtypes = [wintypes.UINT]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k.GlobalSize.restype = ctypes.c_size_t
    k.GlobalSize.argtypes = [wintypes.HGLOBAL]
    if not u.OpenClipboard(None):
        return None
    try:
        h = u.GetClipboardData(13)  # CF_UNICODETEXT; the clipboard keeps it
        p = k.GlobalLock(h) if h else None
        if not p:
            return ""
        try:
            raw = ctypes.string_at(p, min(k.GlobalSize(h), most * 2))
        finally:
            k.GlobalUnlock(h)
        return raw.decode("utf-16-le", "replace").partition("\0")[0]
    finally:
        u.CloseClipboard()


def _copy_windows(text):
    import ctypes
    from ctypes import wintypes

    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u.SetClipboardData.restype = wintypes.HANDLE
    u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = text.encode("utf-16-le") + b"\0\0"
    if not u.OpenClipboard(None):
        return False
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not h:
            return False
        p = k.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        if not u.SetClipboardData(13, h):  # CF_UNICODETEXT; the clipboard owns it now
            k.GlobalFree(h)
            return False
        return True
    finally:
        u.CloseClipboard()
