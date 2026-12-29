# SPDX-License-Identifier: GPL-3.0-or-later
"""oncord in a folder the user chose: choosing it, the installer, updates, moving and removing. With the real
install.sh, see folder_tools.py."""

import os
import shlex
import shutil
import subprocess
from pathlib import Path

from folder_tools import (
    MINE,
    ODD,
    RAN,
    REPO,
    STAND_IN,
    app,
    apps,
    backend,
    bin_,
    clean_up,
    data,
    disk,
    home,
    install_folder,
    launcher,
    oi,
    old_release,
    refused,
    release,
    tmp,
    tools,
    tree,
    update,
    works_in,
)


def test_refusals():
    games = disk("refusals")
    assert install_folder.choose(str(games)) == games / "oncord"
    assert install_folder.choose(str(games / "oncord")) == games / "oncord"
    assert install_folder.choose("~") == home / "oncord"
    (games / "link").symlink_to(home)
    assert install_folder.choose(str(games / "link")) == home / "oncord"
    for same in (data, app, data.parent, f"{data}/../oncord/app/"):
        assert install_folder.choose(str(same)) == app
    refused(data / "petpet", "its own data")
    (home / ".config").mkdir(exist_ok=True)
    refused(home / ".config", "its own data")
    refused(games / "typo", "typo isn't there")
    refused(games / "a\nb", "a character")
    refused(games / "a\\b", "a character")
    refused(os.fsdecode(bytes(games) + b"/\xff"), "a character")

    inside = games / "oncord"
    inside.mkdir()
    assert install_folder.choose(str(games)) == inside, "an empty one is fine"
    (inside / "mine").write_text("x")
    refused(games, "something else in", str(inside))
    (inside / "mine").unlink()
    (inside / ".git").mkdir()
    (inside / install_folder.LIST).write_text("VERSION\n")
    refused(games, "something else")
    shutil.rmtree(inside)
    inside.write_text("a file")
    refused(games, "something else")
    inside.unlink()
    inside.symlink_to(home / ".config")
    refused(games, "is a link")
    inside.unlink()
    other = games / "oncord.oncord-update"
    other.mkdir()
    (other / "photo.jpg").write_text("x")
    refused(games, "in the way")
    assert (other / "photo.jpg").exists()

    mounted = disk("oncord")  # a disk's own folder can't be swapped
    assert install_folder.choose(str(mounted)) == install_folder.choose(str(tmp)) == mounted / "oncord"
    refused(disk("small", "size=1m"), "too full")
    refused(disk("noexec", "size=2g,noexec"), "can't run")
    refused(disk("readonly", "size=2g,ro"), "can't write")
    refused("/proc", "can't write")

    link = Path.symlink_to
    Path.symlink_to = lambda *_: (_ for _ in ()).throw(PermissionError(1, "vfat"))
    try:
        refused(mounted, "formatted for Linux")
    finally:
        Path.symlink_to = link
    assert not list(mounted.iterdir()) and not data.exists()


def test_installer():
    release("1.0.0")
    b = backend()
    b.install()
    works_in(app, "1.0.0")
    assert not (app / install_folder.LIST).exists() and not (data / "install-folder").exists()
    assert "Exec=" + str(app / "oncord") in (apps / "discord.desktop").read_text(encoding="utf-8")
    refused(app / "core", "its own data")
    (data / "oncord.log").write_text("log")

    odd = disk("second") / ODD
    odd.mkdir()
    dest = odd / "oncord"
    b.choose(str(odd))
    s = b.state()
    assert (s["folder"], s["from"], s["default"], s["missing"]) == (dest, app, False, None)

    release("1.0.1", {"install.sh": 'case "$*" in *--prepared*) exit 1 ;; esac\n'})
    lines = []
    b.log = lines.append
    try:
        b.install()
        raise AssertionError("a failed move counted as done")
    except RuntimeError:
        works_in(app, "1.0.0")
        assert not dest.exists()

    release("1.0.1")
    b.install()
    works_in(dest, "1.0.1")
    assert (data / "oncord.log").exists() and b.state()["from"] is None and not b.state()["default"]

    refused(dest / "core", "inside each other")

    # the user's own files there
    (dest / "notes.txt").write_text("mine")
    (dest / "extra").write_text("mine")
    (dest / "pictures").symlink_to(home)
    release("1.0.2", {"extra": "oncord's"})
    backend().repair()
    works_in(dest, "1.0.2")
    release("1.0.3", {"new": "oncord's"})
    assert update(dest, "1.0.3") == "ready"
    works_in(dest, "1.0.3")
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "mine" and (dest / "pictures").is_symlink()
    assert (dest / "extra.yours").read_text(encoding="utf-8") == "mine"
    assert {"new", "extra", "python"} <= install_folder.listed(dest)
    assert not {"notes.txt", "extra.yours", "pictures"} & install_folder.listed(dest)

    release("1.0.4", {"install.sh": "exit 1\n"})
    before = tree(dest)
    assert update(dest, "1.0.4") == "error" and tree(dest) == before
    works_in(dest, "1.0.3")

    # its disk is away
    gone = odd.with_name("gone")
    odd.rename(gone)
    b = backend()
    s = b.state()
    assert s["root"] is None and str(dest) in s["missing"]
    refused("", "isn't there now", by=lambda _: b.install())
    assert not odd.exists()
    fake = tools / "discord"
    fake.write_text(f'#!/bin/sh\necho "$*" >{shlex.quote(str(tmp))}/ran\n')
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{tools}:/usr/bin:/bin")
    subprocess.run([str(bin_ / "discord"), "--url", "discord://x y"], env=env, check=True, capture_output=True)
    assert (tmp / "ran").read_text(encoding="utf-8") == "--url discord://x y\n"
    entry = (apps / "discord.desktop").read_text(encoding="utf-8")
    assert f"Exec={bin_ / 'discord'} %u\n" in entry
    kept = shutil.copytree(home, tmp / "home-before", symlinks=True)
    lines = []
    backend(lines).uninstall()
    assert any("Delete them" in line for line in lines), lines
    assert (apps / "discord.desktop").read_text(encoding="utf-8") == MINE and not data.exists()
    assert not (bin_ / "discord").exists() and not (bin_ / "oncord").is_symlink()
    gone.rename(odd)
    assert (dest / "VERSION").exists()
    shutil.copytree(kept, home, symlinks=True, dirs_exist_ok=True)
    works_in(dest, "1.0.3")

    third = tmp / "third"
    third.mkdir()
    release("1.0.5")
    b = backend()
    b.choose(str(third))
    b.install()
    works_in(third / "oncord", "1.0.5")
    assert sorted(p.name for p in dest.iterdir()) == ["extra.yours", "notes.txt", "pictures"] and home.is_dir()
    b.choose(str(app))
    b.install()
    works_in(app, "1.0.5")
    assert not (third / "oncord").exists() and not (data / "install-folder").exists()

    b.choose(str(third))
    b.install()
    (third / "neighbour").write_text("mine")
    b.uninstall()
    assert [p.name for p in third.iterdir()] == ["neighbour"] and not data.exists()
    assert (apps / "discord.desktop").read_text(encoding="utf-8") == MINE
    assert not (apps / "oncord.desktop").exists() and not (bin_ / "oncord").is_symlink()


def reset():
    for path in (data, bin_, home / ".config/autostart"):
        subprocess.run(["rm", "-rf", str(path)], check=True)
    (apps / "oncord.desktop").unlink(missing_ok=True)
    (apps / "discord.desktop").write_text(MINE)


def installed_in(folder, version="1.0.0"):
    """As by the installer, with something of the user's in it."""
    reset()
    release(version)
    b = backend()
    b.choose(str(folder))
    b.install()
    dest = b.dest
    works_in(dest, version)
    if dest != app:
        (dest / "notes.txt").write_text("mine")
        (dest / "pics").mkdir(exist_ok=True)
        (dest / "pics/p").write_text("mine")
    return dest


def users_files(folder):
    return (
        (folder / "notes.txt").read_text(encoding="utf-8") == (folder / "pics/p").read_text(encoding="utf-8") == "mine"
    )


def fails(do, *words):
    try:
        do()
    except (install_folder.Refused, RuntimeError) as e:
        assert all(w in str(e) for w in words), e
        return
    raise AssertionError("it worked")


def test_one_disk_at_two_places():
    here, there = disk("here"), tmp / "there"
    dest = installed_in(here)
    there.mkdir()
    subprocess.run(["mount", "--bind", str(here), str(there)], check=True)
    before = tree(dest)
    assert install_folder.choose(str(there)) == dest
    fails(lambda: install_folder.remove(there / "oncord", print), "where oncord is now")
    install_folder.begin(dest, there / "oncord")
    assert not install_folder.moving() and tree(dest) == before
    b = backend()
    b.choose(str(there))
    assert b.state()["from"] is None
    b.install()
    works_in(dest, "1.0.0")
    assert users_files(dest)
    # the first place is gone, the other still there
    subprocess.run(["umount", str(here)], check=True)
    b = backend()
    b.choose(str(there))
    b.install()
    works_in(there / "oncord", "1.0.0")
    assert users_files(there / "oncord")


def test_newest_release_too_old():
    settings = home / ".config/oncord/settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    betas = '{"test_versions": true}'
    dest = installed_in(disk("beta"), "0.2.9-beta.1")
    other = disk("beta-other")
    settings.write_text(betas)
    old_release()
    before = tree(dest), tree(apps), tree(bin_)
    for folder in (None, other):
        b, closed = backend(), []
        b.close_discord = lambda closed=closed: closed.append(1)
        if folder:
            b.choose(str(folder))
        fails(b.install, install_folder.NOT_YET, "Nothing was changed")
        assert not closed and settings.read_text(encoding="utf-8") == betas and not list(other.iterdir())
        works_in(dest, "0.2.9-beta.1")
    # betas switched off: the updater doesn't even download it, nor a later one that can't
    assert update(dest, "0.2.8") == "error"
    release("0.2.9", without=["core/install_folder.py"])
    assert update(dest, "0.2.9") == "error"
    assert (tree(dest), tree(apps), tree(bin_)) == before
    release("0.2.9")
    assert update(dest, "0.2.9") == "ready"
    works_in(dest, "0.2.9")

    old_release()
    b = backend()
    b.choose(str(app))
    b.install()
    works_in(app, "0.2.8")
    assert "false" in settings.read_text(encoding="utf-8") and users_files(dest)
    settings.unlink()


def test_list_is_gone():
    dest = installed_in(disk("unlisted"))
    for damage in (lambda f: f.unlink(), lambda f: f.write_text("")):
        damage(dest / install_folder.LIST)
        b = backend()
        s = b.state()
        assert s["unlisted"] and not s["missing"] and s["root"] == dest
        b.repair()
        works_in(dest, "1.0.0")
        assert not b.state()["unlisted"] and users_files(dest)
        assert not {"notes.txt", "pics"} & install_folder.listed(dest) and not list(dest.glob("*.yours"))
    (dest / install_folder.LIST).unlink()
    release("1.0.1")
    assert update(dest, "1.0.1") == "ready" and install_folder.ours(dest) and users_files(dest)
    (dest / install_folder.LIST).unlink()
    lines = []
    backend(lines).uninstall()
    assert any("kept" in line and "is gone" in line for line in lines), lines
    assert users_files(dest) and (dest / "VERSION").exists() and not data.exists()
    refused(dest, "something else")
    assert {"VERSION", "core"} <= install_folder.RELEASE
    text = (REPO / ".github/workflows/release.yml").read_text(encoding="utf-8")
    packed = next(line.split()[2:-1] for line in text.splitlines() if line.strip().startswith("cp -r core"))
    assert set(packed) <= install_folder.RELEASE, "a new name in the release"


def test_disk_away_and_no_normal_discord():
    dest = installed_in(disk("away"))
    dest.rename(dest.with_name("gone"))
    nothing = tmp / "nothing"
    nothing.write_text("")
    real = [os.path.realpath(p) for p in [Path("/usr/bin/discord")] if p.exists()]
    for path in real:
        subprocess.run(["mount", "--bind", str(nothing), path], check=True)
    (tools / "discord").unlink(missing_ok=True)
    (tools / "notify-send").write_text(STAND_IN)
    (tools / "notify-send").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{tools}:/usr/bin:/bin")

    def opened():
        RAN.write_text("")
        done = subprocess.run([str(bin_ / "discord"), "--url", "--", "discord://a b"], env=env, capture_output=True)
        return done.returncode, RAN.read_text(encoding="utf-8").splitlines()

    code, ran = opened()
    assert code == 1 and len(ran) == 1 and "no other Discord was found" in ran[0], ran
    for version in ("2.0.9", "2.0.10"):
        phoenix = home / f".config/discord/phoenix-{version}/bin/discord-phoenix"
        phoenix.parent.mkdir(parents=True, exist_ok=True)
        phoenix.write_text(f'#!/bin/sh\necho "{version} $*" >>{shlex.quote(str(RAN))}\n')
        phoenix.chmod(0o755)
    code, ran = opened()
    assert code == 0 and "opens without it" in ran[0] and ran[1:] == ["2.0.10 discord://a b"], ran
    shutil.rmtree(home / ".config/discord/phoenix-2.0.10")
    for path in real:
        subprocess.run(["umount", path], check=True)


class Cut(BaseException):
    pass


def test_cut_moves():
    """Killed at each step, then installed again as people do: one whole oncord, and the user's files."""
    first, second = disk("first"), disk("second-one")
    steps = {
        "fetch": oi.Backend, "run": oi.Backend, "_moved": oi.Backend, "record": install_folder,
        "remove": install_folder, "_empty": install_folder, "_follow": install_folder, "end": install_folder,
    }  # fmt: skip
    places = ((app, first), (first, second), (first, app))
    for start, target in places:
        for name, owner in steps.items():
            for nth in range(3 if name == "run" else 1):
                for after in (False, True):
                    for folder in (first, second):
                        shutil.rmtree(folder / "oncord", ignore_errors=True)
                    dest = installed_in(start)
                    real, clear, calls = getattr(owner, name), install_folder.clear, []

                    def step(*args, real=real, nth=nth, after=after, calls=calls, **kw):
                        calls.append(1)
                        if len(calls) != nth + 1:
                            return real(*args, **kw)
                        if after:
                            real(*args, **kw)
                        install_folder.clear = lambda _folder: None  # nobody left to clean up
                        raise Cut

                    setattr(owner, name, step)
                    b = backend()
                    b.choose(str(target))
                    try:
                        b.install()
                    except Cut:
                        pass
                    finally:
                        setattr(owner, name, real)
                        install_folder.clear = clear
                    where = (start.name, target.name, name, nth, after)
                    if len(calls) <= nth:
                        continue  # no such step here
                    backend().install()
                    now = install_folder.current()
                    works_in(now, "1.0.0")
                    copies = [f for f in (app, first / "oncord", second / "oncord") if install_folder.whole(f)]
                    assert copies == [now] and not install_folder.moving(), (where, copies)
                    assert start == app or users_files(dest) or users_files(now), where


def opened():
    """The folders whose oncord Discord's entry, its command and oncord's own entry open."""
    command = (bin_ / "discord").read_text(encoding="utf-8")
    texts = [p.read_text(encoding="utf-8") for p in (apps / "discord.desktop", apps / "oncord.desktop")]
    texts = [command, *(t.replace(str(bin_ / "discord"), command) for t in texts)]
    places = [app, *(f / "oncord" for f in tmp.iterdir())]
    assert all(any(f"{p}/oncord" in t for p in places) for t in texts), texts
    return [p for p in places if any(f"{p}/oncord" in t for t in texts)]


def cut_before_inject(start, target):
    """A move killed when install.sh had changed the `oncord` link, but not Discord's entry and command."""
    dest = installed_in(start)
    entries = {p: p.read_text(encoding="utf-8") for p in (apps / "discord.desktop", bin_ / "discord")}
    b, real = backend(), oi.Backend._moved
    b.choose(str(target))

    def cut(*_):
        raise Cut

    oi.Backend._moved = cut
    try:
        b.install()
    except Cut:
        pass
    finally:
        oi.Backend._moved = real
    for path, text in entries.items():
        path.write_text(text)
    return dest


def offline_install(lines):
    b = backend(lines)

    def fetch(*_):
        raise RuntimeError("no connection")

    b.fetch = fetch
    fails(b.install, "no connection")


def test_cut_between_the_shortcuts():
    first, second = disk("link-first"), disk("link-second")
    for start, target in ((app, first), (first, second)):
        lines, old = [], cut_before_inject(start, target)
        assert len(opened()) == 2
        offline_install(lines)
        assert opened() == [target / "oncord"] and not install_folder.moving(), lines
        assert not install_folder.whole(old) and (start == app or users_files(old) or users_files(target / "oncord"))

    # they can't be changed: both stay, until an install works
    third = disk("link-third")
    old, now = cut_before_inject(app, third), third / "oncord"
    script = (now / "install.sh").read_text(encoding="utf-8")
    (now / "install.sh").write_text("exit 1\n")
    for _ in range(2):
        lines = []
        offline_install(lines)
        assert any("both copies stay" in line for line in lines), lines
        assert install_folder.whole(old) and install_folder.whole(now) and install_folder.moving() == (old, now)
    backend().install()
    assert (now / "install.sh").read_text(encoding="utf-8") == script
    works_in(now, "1.0.0")
    assert opened() == [now] and not install_folder.moving()


def test_only_the_users_files_are_left():
    dest, target = installed_in(disk("emptied")), disk("emptied-to")
    lines, b, real = [], backend(), install_folder.end
    b.choose(str(target))

    def cut():
        raise Cut

    install_folder.end = cut
    try:
        b.install()
    except Cut:
        pass
    finally:
        install_folder.end = real
    install_folder.begin(dest, target / "oncord")
    assert sorted(os.listdir(dest)) == ["notes.txt", "pics"]
    backend(lines).install()
    assert users_files(dest) and not install_folder.moving()
    assert f"kept what else is in {dest}" in lines and not any("delete" in line for line in lines), lines


def test_damaged_notes():
    dest = installed_in(app)
    for text in ("/\n/\n", f"{dest}\n/\n", "/etc\n/usr\n", "oncord\noncord\n", "\n\n", "\0\n\0\n"):
        (data / "install-moving").write_text(text)
        assert install_folder.moving() is None, text
        backend().install()
        works_in(dest, "1.0.0")
    for text in ("/\n", "/etc\n", "oncord\n"):
        (data / "install-folder").write_text(text)
        assert install_folder.recorded() is None, text
        backend().install()
        works_in(dest, "1.0.0")


def test_newest_version_known_before():
    here, installed = disk("known"), installed_in(app)
    before = os.environ.pop("ONCORD_INSTALLER_SOURCE")

    def after(newest, folder=None):
        b, got = backend(), []
        if isinstance(newest, str):
            b.latest_release = lambda: newest
        else:
            b.latest_release = lambda: (_ for _ in ()).throw(newest)
        b.close_discord = lambda: got.append("closed")
        b.fetch = lambda *_: got.append("asked") or (_ for _ in ()).throw(RuntimeError("no connection"))
        if folder:
            b.choose(str(folder))
        return b, got

    try:
        b, got = after("0.2.8", here)
        assert not b.state()["choice"]  # not looked up yet
        for do in (b.install, b.get_phoenix):
            fails(do, install_folder.NOT_YET, "Nothing was changed")
        assert not got and not list(here.iterdir()) and not b.state()["choice"]
        works_in(installed, "1.0.0")
        b, got = after("0.2.8")  # without a choice it isn't in the way
        fails(b.install, "no connection")
        assert got == ["closed", "asked"]
        for newest in ("0.2.9", "0.3.0", OSError("offline"), ValueError("no release")):
            b, got = after(newest, here)
            fails(b.install, "no connection")
            assert got == ["asked"] and b.state()["choice"], newest
    finally:
        os.environ["ONCORD_INSTALLER_SOURCE"] = before


def test_unclear_moves_keep_both():
    dest = installed_in(disk("unclear"))
    release("1.0.0")
    shutil.copytree(dest, tmp / "copy/oncord")
    (dest / "core/launcher.py").unlink()
    (tmp / "copy/oncord/VERSION").unlink()
    lines = []
    install_folder.begin(dest, tmp / "copy/oncord")
    install_folder.finish(lines.append)
    assert users_files(dest) and users_files(tmp / "copy/oncord") and (dest / "VERSION").exists()
    assert "isn't clear" in lines[0]


def test_autostart():
    dest = installed_in(app)
    auto = home / ".config/autostart"
    auto.mkdir(parents=True)
    copy = auto / "discord.desktop"
    shutil.copy(apps / "discord.desktop", copy)
    text = copy.read_text(encoding="utf-8").replace("%u", "--start-minimized") + "X-GNOME-Autostart-enabled=true\n"
    copy.write_text(text)
    copy.chmod(0o600)
    other = "[Desktop Entry]\nExec=/opt/else --x\nX-oncord-launcher=true\n"
    (auto / "other.desktop").write_text(other)
    chosen = disk("autostart") / ODD
    chosen.mkdir()
    for folder, opens in (
        (chosen, str(bin_ / "discord")),
        (app, f"{app}/oncord --discord"),
    ):
        b = backend()
        b.choose(str(folder))
        b.install()
        if folder == chosen:
            moved = text.replace(f"{dest}/oncord --discord", opens).replace(f"Icon={dest}", f"Icon={chosen}/oncord")
            assert copy.read_text(encoding="utf-8") == moved
        assert copy.stat().st_mode & 0o777 == 0o600
    # through the command, which opens the right one after each move
    assert f"Exec={bin_ / 'discord'} --start-minimized\n" in copy.read_text(encoding="utf-8")
    assert (auto / "other.desktop").read_text(encoding="utf-8") == other
    copy.write_text(text)
    launcher.uninject()
    b.choose(str(chosen))
    b.install()
    assert not any(p.name.endswith("tmp") for p in auto.iterdir())
    reset()


def test_mounted_inside():
    """v0.2.8 and older emptied such a disk."""
    release("1.0.1")
    photos = disk("photos")
    (photos / "photo.jpg").write_text("x")
    elsewhere = disk("elsewhere")
    for folder in (app, disk("around")):
        dest = installed_in(folder)
        for inside in (dest / "my photos", dest / "plugins/x"):
            inside.mkdir(parents=True)
            subprocess.run(["mount", "--bind", str(photos), str(inside)], check=True)
            before = tree(dest)
            release("1.0.1")
            assert update(dest, "1.0.1") == "error"
            for do in (
                lambda b: b.repair(),
                lambda b: b.uninstall(),
                lambda b: b.choose(str(elsewhere)) or b.install(),
            ):
                fails(lambda do=do: do(backend()), str(inside), "is mounted in", "Unmount it")
            fails(lambda dest=dest: install_folder.remove(dest, print, last=True), "is mounted in")
            assert tree(dest) == before and [p.name for p in photos.iterdir()] == ["photo.jpg"]
            assert not list(elsewhere.iterdir())
            subprocess.run(["umount", str(inside)], check=True)
            inside.rmdir()
        assert update(dest, "1.0.1") == "ready"
        works_in(dest, "1.0.1")
    backend().uninstall()


def test_no_exchange():
    """A cut between the two renames leaves the only copy beside the folder."""
    here = disk("fat")
    for folder in (app, here):
        for again in ("install", "choose", "uninstall"):
            dest = installed_in(folder)
            (dest / "notes.txt").write_text("mine")
            work = dest.with_name(dest.name + install_folder.WORK)
            work.mkdir()
            dest.rename(work / "old")
            shutil.copytree(work / "old", work / "oncord")
            b = backend()
            if again == "uninstall":
                b.uninstall()
                assert folder == app or sorted(os.listdir(dest)) == ["notes.txt", "pics"]
                shutil.rmtree(dest, ignore_errors=True)
                continue
            if again == "choose":
                b.choose(str(folder if folder == here else data))
            b.install()
            works_in(dest, "1.0.0")
            assert folder == app or users_files(dest)


def test_move_keeps_the_users_files():
    installed_in(app)
    (app / "notes.txt").write_text("mine")
    away = disk("keeps")
    b = backend()
    b.choose(str(away))
    b.install()
    assert [p.name for p in app.iterdir()] == ["notes.txt"] and install_folder.current() == away / "oncord"
    b.choose(str(app))
    b.install()
    works_in(app, "1.0.0")
    assert (app / "notes.txt").read_text(encoding="utf-8") == "mine"


if __name__ == "__main__":
    test_refusals()
    test_installer()
    test_one_disk_at_two_places()
    test_newest_release_too_old()
    test_list_is_gone()
    test_disk_away_and_no_normal_discord()
    test_cut_moves()
    test_cut_between_the_shortcuts()
    test_only_the_users_files_are_left()
    test_damaged_notes()
    test_newest_version_known_before()
    test_unclear_moves_keep_both()
    test_autostart()
    test_mounted_inside()
    test_no_exchange()
    test_move_keeps_the_users_files()
    clean_up()
    print("install folder ok")
