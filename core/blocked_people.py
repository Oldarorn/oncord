# SPDX-License-Identifier: GPL-3.0-or-later
"""Whom you blocked or ignored, for plugins that show or tell what others write. Discord says it once, in READY, so it
is noted also while no plugin needs it."""

import logins

BLOCKED = 2  # relationship type

lists = {}  # id of an account of yours, None if not known -> {"blocked": {user id}, "ignored": {user id}}


def _new():
    return {"blocked": set(), "ignored": set()}


def _note(here, r):
    """Full or partial."""
    if not isinstance(r, dict):
        return
    user = r.get("user") if isinstance(r.get("user"), dict) else {}
    uid = str(r.get("user_id") or r.get("id") or user.get("id"))
    if "type" in r:
        (here["blocked"].add if r["type"] == BLOCKED else here["blocked"].discard)(uid)
    if "user_ignored" in r:
        (here["ignored"].add if r["user_ignored"] else here["ignored"].discard)(uid)


def on_dispatch(event, d):
    if not isinstance(d, dict):
        return
    if event == "READY":
        lists[logins.whose()] = here = _new()
        relationships = d.get("relationships")
        for r in relationships if isinstance(relationships, list) else []:
            _note(here, r)
    elif event in ("RELATIONSHIP_ADD", "RELATIONSHIP_UPDATE"):
        _note(lists.setdefault(logins.whose(), _new()), d)
    elif event == "RELATIONSHIP_REMOVE":
        _note(lists.setdefault(logins.whose(), _new()), dict(d, type=0, user_ignored=False))


def _all(which):
    """Of the account that what runs now is about, or of all of yours if that isn't known."""
    who = logins.whose()
    return lists[who][which] if who in lists else set().union(*(one[which] for one in list(lists.values())))


def blocked():
    """User ids."""
    return _all("blocked")


def ignored():
    return _all("ignored")


def wrote(msg):
    """Is the message from somebody you blocked or ignored?"""
    author = msg.get("author") if isinstance(msg, dict) else None
    uid = str(author.get("id")) if isinstance(author, dict) else None
    return uid in blocked() or uid in ignored()
