# SPDX-License-Identifier: GPL-3.0-or-later
# Parts are based on Vencord's TextReplace (index.tsx), GPL-3.0-or-later,
# Copyright (c) 2023 Vendicated and contributors. Changed for oncord, December 2026.
"""Replaces text in the messages you send by your own rules. Regex rules are JS regexes, `/pattern/flags` or a bare
pattern (flag g). Rules that older versions stored as stringRules, regexRules and "rules" run after the Rules
setting."""

import re
import time
from re import _constants as sre
from re import _parser as sre_parser

from oncord_api import SEND_MESSAGE, config, define_settings, json_body, log_line, notify, set_json_body

NAME = "TextReplace"
DESCRIPTION = "Replaces words in the messages you send by your own rules"
SETUP = "write your rules in its settings"
CATEGORY = "Chat"
NEW_POST = re.compile(r"^/channels/(\d+)/threads$")  # in a forum
BAD_REGEX = (re.error, ValueError, OverflowError, RecursionError)
LONGEST = 1.0  # seconds one regex rule may take: oncord does nothing else meanwhile

left_out = set()  # regex rules that took too long, until oncord starts again


SETTINGS = define_settings(
    NAME,
    {
        "replacements": {
            "type": "string",
            "label": "Rules",
            "description": "Written as brb => be right back, separated by semicolons",
            "default": "",
        },
    },
)


def written_rules():
    """Parts without "=>" are skipped."""
    pairs = (part.partition("=>") for part in SETTINGS.store.replacements.split(";"))
    return [_rule(_part(find), _part(repl)) for find, arrow, repl in pairs if arrow]


def _part(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == "`":
        return text[1:-1]
    return text


def _rule(find, replace, only_if=None):
    find, replace, only_if = ("" if text is None else str(text) for text in (find, replace, only_if))
    return {"find": find, "replace": replace.replace("\\n", "\n"), "onlyIfIncludes": only_if}


def stored_rules(kind):
    """stringRules or regexRules, saved by an older version."""
    rules = config(NAME).get(kind)
    return [
        _rule(r.get("find"), r.get("replace"), r.get("onlyIfIncludes"))
        for r in (rules if isinstance(rules, list) else [])
        if isinstance(r, dict)
    ]


def stored_pairs():
    """[find, replace] from before stringRules."""
    pairs = config(NAME).get("rules")
    return [_rule(*r) for r in (pairs if isinstance(pairs, list) else []) if isinstance(r, list) and len(r) == 2]


_W = "A-Za-z0-9_"
_B = f"(?:(?<![{_W}])(?=[{_W}])|(?<=[{_W}])(?![{_W}]))"
_NB = f"(?:(?<=[{_W}])(?=[{_W}])|(?<![{_W}])(?![{_W}]))"


def js_pattern(src, multiline=False):
    """A JS RegExp source as a Python `re` pattern: named groups, \\k<name>, \\u{...}, [^] and [],
    ASCII-only \\d \\w \\b, and $ = end of input without m."""
    out, i, in_class, n = [], 0, False, len(src)
    while i < n:
        c = src[i]
        if c == "\\" and i + 1 < n:
            e = src[i + 1]
            simple = {
                "d": ("[0-9]", "0-9"),
                "w": ("[" + _W + "]", _W),
                "D": ("[^0-9]", None),
                "W": ("[^" + _W + "]", None),
                "b": (_B, "\\x08"),
                "B": (_NB, None),
                "/": ("/", "/"),
            }
            if e in simple and simple[e][in_class] is not None:
                out.append(simple[e][in_class])
            elif e == "k" and src.startswith("<", i + 2) and ">" in src[i + 3 :]:
                end = src.index(">", i + 3)
                out.append(f"(?P={src[i + 3 : end]})")
                i = end + 1
                continue
            elif e == "u" and src.startswith("{", i + 2) and "}" in src[i + 3 :]:
                end = src.index("}", i + 3)
                out.append(f"\\U{int(src[i + 3 : end], 16):08x}")
                i = end + 1
                continue
            else:
                out.append(src[i : i + 2])
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
            out.append("\\[" if c == "[" else c)
        elif c == "[":
            if src.startswith("[^]", i):
                out.append("[\\s\\S]")
                i += 3
                continue
            if src.startswith("[]", i):
                out.append("(?!)")
                i += 2
                continue
            in_class = True
            out.append(c)
            if src.startswith("^", i + 1):
                out.append("^")
                i += 1
        elif src.startswith("(?<", i) and not src.startswith(("(?<=", "(?<!"), i):
            out.append("(?P<")
            i += 3
            continue
        elif c == "$":
            out.append("$" if multiline else "\\Z")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def string_to_regex(text):
    """(compiled pattern, global, sticky), read the way Vencord's stringToRegex does."""
    source, flags = text, ""
    if text and "\n" not in text:
        # "/source/flags": the leading slash and the flags are optional (no flags: "g"). The source ends at the last
        # slash, if only flag letters follow it.
        body = text[1:] if text.startswith("/") and len(text) > 1 else text
        cut = body.rfind("/")
        if cut > 0 and set(body[cut + 1 :]) <= set("gimsuyv"):
            source, flags = body[:cut], "".join(dict.fromkeys(body[cut + 1 :]))
        else:
            source, flags = body, "g"
    py = (re.I if "i" in flags else 0) | (re.S if "s" in flags else 0) | (re.M if "m" in flags else 0)
    return re.compile(js_pattern(source, "m" in flags), py), "g" in flags, "y" in flags


def _repeats(op):
    return op in (sre.MAX_REPEAT, sre.MIN_REPEAT)


def _splits(body):
    """Can one piece of text be this in several ways when it's repeated? As a+ in (a+)+, not in (a+b)+."""
    if len(body) == 1 and body[0][0] is sre.SUBPATTERN:
        return _splits(body[0][1][-1])
    if len(body) == 1 and body[0][0] is sre.BRANCH:
        return any(map(_splits, body[0][1][1]))
    for i, (op, what) in enumerate(body):
        if any(body[k : k + 1].getwidth()[0] for k in range(len(body)) if k != i):
            continue
        if _repeats(op) and what[1] > max(1, what[0]):
            return True
        if op is sre.SUBPATTERN and _splits(what[-1]):
            return True
    return False


def endless(body, more=False):
    """Would it try every way to split a text that doesn't match, twice as many with each letter? more: something
    after it can still fail, else the first way is taken."""
    for i, (op, what) in enumerate(body):
        fails = more or any(not (_repeats(o) and w[0] == 0) for o, w in body[i + 1 :])
        if _repeats(op) and what[1] is sre.MAXREPEAT and (fails or what[0] > 1) and _splits(what[2]):
            return True
        inside = what[1] if op is sre.BRANCH else what if isinstance(what, tuple) else ()
        if any(endless(part, fails) for part in inside if isinstance(part, sre_parser.SubPattern)):
            return True
    return False


def leave_out(number, find):
    """Says so once."""
    if find not in left_out:
        left_out.add(find)
        log_line(f"TextReplace: regex rule {number} takes too long, so it's left out")
        notify(f"TextReplace left out your old regex rule {number}: with some messages it would take forever.")


def expand(repl, m):
    """$$ $& $` $' $1..$99 $<name>."""
    s, out, i, n, groups = m.string, [], 0, len(repl), m.re.groups
    while i < n:
        c = repl[i]
        if c != "$" or i + 1 >= n:
            out.append(c)
            i += 1
            continue
        e = repl[i + 1]
        if e == "$":
            out.append("$")
        elif e == "&":
            out.append(m.group(0))
        elif e == "`":
            out.append(s[: m.start()])
        elif e == "'":
            out.append(s[m.end() :])
        elif "0" <= e <= "9":
            two = repl[i + 1 : i + 3]
            if len(two) == 2 and two.isascii() and two.isdecimal() and 1 <= int(two) <= groups:
                out.append(m.group(int(two)) or "")
                i += 3
                continue
            out.append((m.group(int(e)) or "") if 1 <= int(e) <= groups else "$" + e)
        elif e == "<" and m.re.groupindex and ">" in repl[i + 2 :]:
            end = repl.index(">", i + 2)
            key = repl[i + 2 : end]
            out.append((m.group(key) or "") if key in m.re.groupindex else "")
            i = end + 1
            continue
        else:
            out.append("$" + e)
        i += 2
    return "".join(out)


def js_replace(text, regex, repl, is_global=True, sticky=False):
    if not sticky:
        return regex.sub(lambda m: expand(repl, m), text, count=0 if is_global else 1)
    out, pos = [], 0  # sticky (y): each match must start where the last ended
    while pos <= len(text):
        m = regex.match(text, pos)
        if not m:
            break
        out.append(expand(repl, m))
        if m.end() == m.start():
            out.append(text[pos : pos + 1])
            pos += 1
        else:
            pos = m.end()
        if not is_global:
            break
    return "".join(out) + text[pos:]


def literal_pattern(find):
    """A space at either end also stands for the message's edge."""
    if find.isspace():
        return re.compile(re.escape(find))
    before = "(?:^| )" if find.startswith(" ") else ""
    after = r"(?: |\Z)" if find.endswith(" ") else ""
    return re.compile(before + re.escape(find.removeprefix(" ").removesuffix(" ")) + after)


def usable_rules():
    """(rule, its number if it's a regex, js_replace's arguments after the text), in running order."""
    for rule in written_rules() + stored_rules("stringRules") + stored_pairs():
        if rule["find"]:
            yield rule, 0, (literal_pattern(rule["find"]), rule["replace"])
    for number, rule in enumerate(stored_rules("regexRules"), 1):
        if not rule["find"] or rule["find"] in left_out:
            continue
        try:
            pattern, *how = string_to_regex(rule["find"])
            forever = endless(sre_parser.parse(pattern.pattern, pattern.flags))
        except BAD_REGEX:
            log_line(f"TextReplace: skipped regex rule {number}, it doesn't work")
        else:
            if forever:
                leave_out(number, rule["find"])
            else:
                yield rule, number, (pattern, rule["replace"], *how)


def apply_rules(content):
    if content:
        for rule, number, change in usable_rules():
            if rule["onlyIfIncludes"] in content:  # "" is in every text
                start = time.thread_time()
                content = js_replace(content, *change).strip(" ")
                if number and time.thread_time() - start > LONGEST:
                    leave_out(number, rule["find"])
    return content.strip()


def on_request(req):
    post = NEW_POST.match(req.oncord_path)
    m = post or SEND_MESSAGE.match(req.oncord_path)
    if req.method != "POST" or not m:
        return
    body = json_body(req)
    message = body.get("message") if post and isinstance(body, dict) else body
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        new = apply_rules(message["content"])
        if new != message["content"]:
            message["content"] = new
            set_json_body(req, body)
