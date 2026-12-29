# SPDX-License-Identifier: GPL-3.0-or-later
"""For plugins that change a new message so that Phoenix doesn't ping: a moment later an update gives it back what
Discord sent. If the connection broke meanwhile, the update waits until that one is there again."""

import threading

import logins
import oncord_api

IDS = ("id", "channel_id", "guild_id")


class GiveBack:
    """Call news() for the events in EVENTS."""

    EVENTS = ("READY", "RESUMED", "MESSAGE_UPDATE", "MESSAGE_DELETE", "MESSAGE_DELETE_BULK")

    def __init__(self, seconds=1.0):  # Phoenix pings at once
        self.seconds = seconds
        self.waiting = {}  # message id -> (the update, the connections that need it)
        self._timer = None
        self._lock = threading.RLock()

    def later(self, msg, fields):
        """fields: {name: value} as Discord sent them."""
        connection = logins.this_connection()
        with self._lock:
            update, missing = self.waiting.setdefault(str(msg["id"]), ({}, []))
            update.update({k: msg[k] for k in IDS if msg.get(k)}, **fields)
            if not any(c is connection for c in missing):  # with two accounts a message comes twice
                missing.append(connection)
            self._start()

    def _start(self):
        if self._timer is None:
            self._timer = threading.Timer(self.seconds, self.now)
            self._timer.daemon = True
            self._timer.start()

    def now(self):
        updates = []
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = None
            for mid, (update, missing) in list(self.waiting.items()):
                closed = [c for c in missing if not _is_open(c)]
                if len(closed) < len(missing):
                    updates.append(dict(update))
                missing[:] = closed
                if not closed:
                    del self.waiting[mid]
        for update in updates:
            oncord_api.send_event("MESSAGE_UPDATE", update)

    def stop(self):
        """The plugin was switched off, so it won't hear of a new connection."""
        self.now()
        with self._lock:
            self.waiting.clear()

    def news(self, event, data):
        with self._lock:
            if event in ("READY", "RESUMED"):
                if self.waiting:  # not at once: what was missed came just before RESUMED
                    self._start()
            elif event == "MESSAGE_DELETE":
                self.waiting.pop(str(data.get("id")), None)
            elif event == "MESSAGE_DELETE_BULK":
                for mid in data.get("ids") or []:
                    self.waiting.pop(str(mid), None)
            elif event == "MESSAGE_UPDATE" and str(data.get("id")) in self.waiting:
                update = self.waiting[str(data["id"])][0]
                for field in set(update) & set(data) - set(IDS):  # Phoenix gets a newer one now
                    del update[field]
                if not set(update) - set(IDS):
                    del self.waiting[str(data["id"])]


def _is_open(connection):
    return logins.is_open(connection) if connection else oncord_api.hooks["connected"]()
