# SPDX-License-Identifier: GPL-3.0-or-later
"""The Themes and Backup & Restore pages' lines in native-state.txt, and what their buttons do."""

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["XDG_CONFIG_HOME"] = os.environ["ONCORD_DATA_DIR"] = tmp.name
os.environ["ONCORD_NO_NATIVE_BRIDGE"] = "1"
sys.path.insert(0, str(ROOT / "core"))
import oncord  # noqa: F401
import oncord_native
import plugin_loader
import settings_page
import settings_store
import themes

assert str(oncord_native.DIR).startswith(tmp.name)
(themes.folder() / "night.theme.css").write_text(
    "/**\n * @name Night\n * @description Darker\n */\n:root { --background-primary: #000; }", encoding="utf-8"
)


def lines():
    oncord_native.write_state()
    return oncord_native.STATE.read_text(encoding="utf-8").splitlines()


def theme():
    return next(line for line in lines() if line.startswith("%~themes\t")).split("\t")


assert theme()[:6] == ["%~themes", "night.theme.css", "bool", "0", "Night", "Darker"], theme()
oncord_native.REQUESTS.write_text("%~themes\tnight.theme.css\t1\n", encoding="utf-8")
assert oncord_native.apply_requests() is True
assert settings_store.settings()["themes"] == ["night.theme.css"] and theme()[3] == "1"

sizes = next(p for p in plugin_loader.PLUGINS if p.NAME == "MessageLatency").SETTINGS
key = next(k for k, d in sizes.defs.items() if d["type"] == "number")
for bad in ("inf", "-1e400", "nan"):
    before = sizes.get(key)
    oncord_native.REQUESTS.write_text(f"%MessageLatency\t{key}\t{bad}\nMessageLatency\t1\n", encoding="utf-8")
    assert oncord_native.apply_requests() is True and sizes.get(key) == before
    assert settings_store.settings()["plugins"].pop("MessageLatency") is True, bad
real, oncord_native.hooks["set_plugin_setting"] = oncord_native.hooks["set_plugin_setting"], lambda *a: 1 / 0
oncord_native.REQUESTS.write_text("%A\tb\t1\nMessageLatency\t0\n", encoding="utf-8")
assert oncord_native.apply_requests() is True
assert settings_store.settings()["plugins"]["MessageLatency"] is False
oncord_native.hooks["set_plugin_setting"] = real

settings_page.backup.pick_file = lambda: pathlib.Path("x.json")
settings_page.backup.read = lambda path: (None, "That isn't an oncord backup")
restored = []
settings_page.backup.import_settings = lambda found: restored.append(found) or (True, "Restored")
told = []
settings_page.notices.show_notice = lambda title, body: told.append(body)
settings_page.restore_backup()
assert told == ["That isn't an oncord backup"], told
assert "%~backup\tstatus\ttext\tThat isn't an oncord backup" in "\n".join(lines())


# the first click asks, the second one is the yes
found = ({}, {})
settings_page.backup.read = lambda path: (found, "Really?")
settings_page.restore_backup()
assert told[-1] == "Really?" and not restored
settings_page.restore_backup()
assert not restored and told[-1] == "Really?", "a double click isn't a yes"
settings_page._restore["asked"] -= 2
settings_page.backup.pick_file = lambda: 1 / 0
settings_page.restore_backup()
assert restored == [found] and told[-1] == "Restored" and settings_page._restore["found"] is None
settings_page.backup.pick_file = lambda: pathlib.Path("x.json")
settings_page.restore_backup()
settings_page._restore["asked"] -= 61
settings_page.restore_backup()
assert len(restored) == 1 and told[-1] == "Really?", "too late, so it asks again"
settings_page._forget_restore(found)
assert settings_page._restore["found"] is None and "Nothing was restored" in "\n".join(lines())


def broken():
    raise ValueError("settings.json is broken")


settings_page.backup.export_settings = broken
settings_page.save_backup()
assert told[-1] == "Couldn't save the backup", told
assert any(line.startswith("%~backup\tleft_out\ttext\tLeaves out") for line in lines()), lines()
assert not any(line.startswith("~") for line in lines())

# Copy Plugins List
copied, said = [], []
settings_page.copy_text = lambda text: copied.append(text) or True
settings_page.notices.show_notice = lambda title, body: said.append((title, body))
settings_page._in_background = lambda run: run()
oncord_native.fit = lambda: oncord_native.Fit(1, "2.0.1", True, frozenset({"PinDMs"}))
settings_page.updater.beta_names[settings_page.updater.current_version()] = "9.9.9-beta.2"
systems = (ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml").read_text(encoding="utf-8")
assert f"- {settings_page._system()}\n" in systems, settings_page._system()
settings_page._system = lambda: "Linux x86-64"
own = settings_page.own_plugins
ours = [p.NAME for p in plugin_loader.PLUGINS]
labels = [settings_page.plugin_info.label(p) for p in plugin_loader.PLUGINS]


def copy(*on, but=()):
    switches = {n: (n in on or on == ("all",)) and n not in but for n in ours}
    settings_store.edit_settings(lambda data: data.update(plugins=switches, secret="not this"))
    settings_page.page_action("copy_plugins")
    return copied[-1]


head = "oncord v9.9.9-beta.2, Discord Phoenix 2.0.1, Linux x86-64\nPlugins on "
assert copy() == f"{head}(0 of {len(ours)}): none", copied
assert said == [("Plugins List", "Copied. Paste it into your bug report")], said
assert "%~list\tstatus\ttext\tCopied. Paste it into your bug report\t" in "\n".join(lines())
settings_page._list_status["until"] = 0
assert "%~list\tstatus\ttext\t\t" in "\n".join(lines())
plugin_loader.failed(plugin_loader.find("Translate"))
text = copy("PinDMs", "Translate")
assert text == f"{head}(2 of {len(ours)}): Pin DMs, Translate\nOff with this Phoenix: Pin DMs\nHad errors: Translate", (
    text
)
folder = own.open_folder() / "my_thing"
folder.mkdir()
(folder / "plugin.py").write_text('NAME = "MyThing"\n', encoding="utf-8")
(own.folder() / "bad_one").mkdir()
own.allow()
own._set_on(["my_thing", "bad_one"], True)
own.sync()
text = copy("Translate")
assert text.endswith("\nMy own plugins: Bad One (error), My Thing") and "(1 of " in text and tmp.name not in text, text
own._set_on(["my_thing", "bad_one"], False)
own.sync()
plugin_loader.resume()
oncord_native.fit = lambda: None
text = copy("all")
assert "Discord Phoenix unknown" in text and text.endswith("): all"), text
text = copy("all", but=("PinDMs", "Translate"))
assert text.endswith("): all except Pin DMs, Translate"), text
half = copy(*ours[::2])
assert half.endswith(": " + ", ".join(labels[::2])) and len(half) < 2000, half
# as bad as it gets: every plugin unfit, with an error, and many of the user's own
oncord_native.fit = lambda: oncord_native.Fit(1, "2.0.1", True, frozenset(ours))
real_own, own.switched_on = own.switched_on, lambda: [("x" * 60, True)] * 60
for name in ours:
    plugin_loader.failed(plugin_loader.find(name))
for n in range(0, len(ours), 10):
    text = copy("all", but=ours[:n])
    assert len(text) <= settings_page.MOST_CHARS and "more" in text, (n, len(text))
own.switched_on = real_own
settings_page.copy_text = lambda text: False
copy()
assert said[-1][1].startswith(("Not copied", "Couldn't reach")), said[-1]
print("page parts ok")
