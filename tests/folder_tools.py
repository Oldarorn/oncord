# SPDX-License-Identifier: GPL-3.0-or-later
"""For the tests of oncord in a folder the user chose. Importing this runs the test again with mounts and processes of
its own, in a temporary HOME. Disks are small tmpfs mounts nobody else sees, and a stand-in lies over the real Discord."""

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

if not sys.platform.startswith("linux"):
    print("skip: the folder can be chosen on Linux only")
    sys.exit(0)
# disks of our own, and no process but ours
ALONE = ["unshare", "--user", "--map-root-user", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc"]
if os.environ.pop("ONCORD_TEST_ALONE", None) != str(os.getppid()):
    if subprocess.run([*ALONE, "true"], capture_output=True).returncode == 0:
        env = dict(os.environ, ONCORD_TEST_ALONE="0")
        sys.exit(subprocess.run([*ALONE, sys.executable, *sys.argv], env=env).returncode)
    print("skip: needs its own mounts (unshare)")
    sys.exit(0)

from helpers import temp_home

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "installer"), str(REPO / "core")]
for name in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_CACHE_HOME"):
    os.environ.pop(name, None)
home = Path(os.path.realpath(temp_home("oncord-folder-")))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
import oncord_installer as oi

import install_folder
import launcher

tmp = Path(tempfile.mkdtemp(prefix="oncord-disks-"))
data, apps, bin_ = home / ".local/share/oncord", home / ".local/share/applications", home / ".local/bin"
app = data / "app"
site, tools = tmp / "site", tmp / "tools"
for folder in (site, tools, apps, home / ".config/discord/phoenix-2.0.9/bin"):
    folder.mkdir(parents=True)
(home / ".config/discord/phoenix-2.0.9/bin/discord-phoenix").write_text("#!/bin/sh\n")
MINE = "[Desktop Entry]\nName=Discord\nExec=/usr/bin/discord --url -- %u\nType=Application\n"
(apps / "discord.desktop").write_text(MINE)
ASSET = "oncord-update-linux.tar.gz"
RAN = tmp / "ran"  # what was opened, by the stand-ins
STAND_IN = f'#!/bin/sh\n[ "${{0##*/}}" = notify-send ] && shift 3\necho "${{0##*/}}: $*" >>{shlex.quote(str(RAN))}\n'
(tmp / "stand-in").write_text(STAND_IN)
(tmp / "stand-in").chmod(0o755)
for name in ("discord", "discord-ptb", "discord-canary", "notify-send"):
    if (real := Path("/usr/bin", name)).exists():
        subprocess.run(["mount", "--bind", str(tmp / "stand-in"), os.path.realpath(real)], check=True)
os.environ["ONCORD_INSTALLER_SOURCE"] = str(site)  # never the real GitHub
os.sync = lambda: None  # hundreds of installs, all in memory
ODD = 'My Gämes: $LIB `x` "y" 100% it\'s'


def disk(name, options="size=2g"):
    place = tmp / name
    place.mkdir()
    subprocess.run(["mount", "-t", "tmpfs", "-o", options, "tmpfs", str(place)], check=True)
    return place


packed = []


def release(version, more=(), without=()):
    if packed == [version, dict(more), list(without)]:
        return
    packed[:] = version, dict(more), list(without)
    src = tmp / "src" / "oncord"
    shutil.rmtree(src.parent, ignore_errors=True)
    src.mkdir(parents=True)
    for name in ("install.sh", "oncord", "launchers", "core", "assets"):
        copy = shutil.copytree if (REPO / name).is_dir() else shutil.copy
        copy(REPO / name, src / name, **({"ignore": lambda *_: ["__pycache__"]} if copy is shutil.copytree else {}))
    (src / "VERSION").write_text(version + "\n")
    python = src / "python/bin/python"
    python.parent.mkdir(parents=True)
    quick = 'case "$*" in *mitmproxy*|*compileall*) exit 0 ;; esac'  # what install.sh checks first
    python.write_text(f'#!/bin/sh\n{quick}\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    for name, text in dict(more).items():
        (src / name).write_text(text)
    for name in without:
        (src / name).unlink()
    with tarfile.open(site / ASSET, "w:gz") as t:
        t.add(src, "oncord")
    digest = hashlib.sha256((site / ASSET).read_bytes()).hexdigest()
    (site / "SHA256SUMS").write_text(f"{digest}  {ASSET}\n")


def old_release():
    """As v0.2.8: knows nothing about a folder."""
    lines = (REPO / "install.sh").read_text(encoding="utf-8").splitlines(keepends=True)
    script = "".join(line for line in lines if "install_folder" not in line)
    release("0.2.8", {"install.sh": script}, without=["core/install_folder.py"])


def refused(chosen, *words, by=install_folder.choose):
    try:
        by(str(chosen))
    except install_folder.Refused as e:
        assert all(w in str(e) for w in words), (chosen, e)
        return
    raise AssertionError(f"{chosen} wasn't refused")


def works_in(folder, version):
    """Everything opens the oncord there, and there is no other."""
    assert (folder / "VERSION").read_text(encoding="utf-8").strip() == version
    assert (bin_ / "oncord").resolve() == folder / "oncord"
    assert not list(folder.parent.glob("*.oncord-update")) and not list(folder.parent.glob(".oncord-??*"))
    entry = (apps / "oncord.desktop").read_text(encoding="utf-8")
    assert f"Exec={launcher._desktop_quote(str(folder / 'oncord'))}\n" in entry, entry
    assert folder == app or not app.exists()
    assert install_folder.current() == folder and not install_folder.missing()


def tree(folder):
    return sorted((str(p.relative_to(folder)), p.is_file() and p.read_bytes()) for p in folder.rglob("*"))


def backend(lines=None):
    b = oi.Backend(log=(lines if lines is not None else []).append)
    b.close_discord = lambda: False
    return b


UPDATER = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/core")
import updater
updater.install_kind = lambda: "linux"
updater._get = lambda url, timeout=0: updater.urllib.request.urlopen(url)  # the files are on this PC
updater.latest_release = lambda: (sys.argv[3], {f.name: f.as_uri() for f in Path(sys.argv[2]).iterdir()})
updater.check_once()
print(json.dumps([updater.status["state"], updater.status["error"]]))
"""


def update(folder, version):
    cmd = [sys.executable, "-c", UPDATER, str(folder), str(site), version]
    done = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)[0]


def clean_up():
    for place in tmp.iterdir():
        if place.is_mount():
            subprocess.run(["umount", "-l", str(place)], check=True)
    shutil.rmtree(tmp)
    shutil.rmtree(home)
