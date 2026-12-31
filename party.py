"""Party mode: keeps the list the same for everyone who joined with the same code.

The relay (see relay/) holds the party's list. Changes made here show at once and wait in `pending` until
the relay has answered them, so the tracker keeps working while the connection is lost.
"""
import json
import secrets
import ssl
import threading
import time
import traceback

import certifi
from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import connect

from runelist import NAMES

RELAY = "https://expedition-relay.dougsetrelay.workers.dev"      # empty: no party mode
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"       # without letters that look like digits
MAX_BLASTS = 60             # the relay's limit
LONGEST_WAIT = 60   # seconds between tries to connect

TAKEN = 4009
STOPPED = {         # the relay's reasons to close for good
    4000: "Party mode didn't understand the relay. Is this the newest version?",
    4001: "Left the party: this tracker joined it from another window",
    4004: "There is no party with this code",
    4010: "This party is full",
}


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def read_code(text):
    """The code in what someone typed, or None."""
    code = text.upper().replace(" ", "").replace("-", "")
    return code if len(code) == 8 and set(code) <= set(ALPHABET) else None


def checked(picks):
    """The relay's picks, without anything that doesn't belong there."""
    result = []
    for pick in picks:
        names = pick["carried"]
        if not isinstance(pick["id"], str) or not all(n is None or isinstance(n, str) for n in names):
            raise ValueError("bad pick")
        result.append({"id": pick["id"], "carried": list(names)})
        if isinstance(pick.get("loot"), str):
            result[-1]["loot"] = pick["loot"]
        if isinstance(pick.get("spot"), str):
            result[-1]["spot"] = pick["spot"]
        runes = pick.get("runes")
        if isinstance(runes, list) and all(isinstance(n, str) for n in runes):
            result[-1]["runes"] = runes
    return result


def checked_blasts(blasts):
    """The same for the explosives of a party's host."""
    result = []
    for blast in blasts if isinstance(blasts, list) else ():
        try:
            x, y = blast["at"]
            result.append({"area": int(blast["area"]), "at": [float(x), float(y)]})
            if isinstance(blast.get("spot"), str):
                result[-1]["spot"] = blast["spot"]
        except (KeyError, TypeError, ValueError):
            result.append(None)
    return result


def replay(picks, changes):
    """The list as it will be once the relay has these changes too."""
    picks = list(picks)
    for change in changes:
        kind, pick = change["type"], change.get("pick")
        if pick:
            at = next((i for i, p in enumerate(picks) if p["id"] == pick["id"]), None)
            if at is not None:
                picks[at] = pick
            elif kind == "pick":
                picks.append(pick)
        else:
            gone = change["ids"] if kind == "clear" else [change["id"]]
            picks = [p for p in picks if p["id"] not in gone]
    return picks


class Party:
    def __init__(self, tracker, relay=None):
        self.tracker = tracker
        self.relay = (RELAY if relay is None else relay).rstrip("/")
        self.file = tracker.folder / "party.json"
        self.member = secrets.token_hex(16)     # secret: it proves who the host is
        self.code, self.create, self.joined, self.host = None, False, False, False
        self.pending = []           # changes the relay hasn't answered yet
        self.aside = None           # this tracker's own list, while it shows a party's
        self.online, self.people, self.message = False, 0, None
        self._turn = 0              # changes with every join and leave
        if self.relay:
            self._load()
            tracker.share = self.share
        self._number = max((c["n"] for c in self.pending), default=0)

    def _load(self):
        try:
            data = json.loads(self.file.read_text("utf-8"))
            saved = [data[k] for k in ("member", "code", "create", "joined", "host", "pending", "aside")]
        except (OSError, ValueError, KeyError, TypeError):
            return
        self.member, self.code, self.create, self.joined, self.host, self.pending, self.aside = saved

    def _save(self):
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps({k: getattr(self, k) for k in (
            "member", "code", "create", "joined", "host", "pending", "aside")}), "utf-8")
        temp.replace(self.file)

    @property
    def can_clear(self):
        return self.host or not self.joined

    def status(self):
        """One line for the window, or None outside a party."""
        if not self.code:
            return self.message
        if not self.online:
            return (f"Party {self.code}: not connected, trying again. Your picks are kept." if self.joined
                    else self.message or f"Connecting to party {self.code}")
        return f"Party {self.code}: {self.people} here" + (", you are the host" if self.host else "")

    def start(self):
        """Creates a party that begins with this tracker's list."""
        self._enter(new_code(), create=True)

    def join(self, code):
        """Shows the party's list. This tracker's own comes back after leaving."""
        self._enter(code, create=False)

    def _enter(self, code, create):
        with self.tracker.lock:
            self.leave()
            self.code, self.create = code, create
            self._save()

    def leave(self, message=None):
        with self.tracker.lock:
            if self.aside is not None:
                self.tracker.replace(self.aside)
            self._turn += 1
            self.code, self.create, self.joined, self.host = None, False, False, False
            self.pending, self.aside = [], None
            self._warn_about(())
            self.tracker.party_blasts = None
            self.online, self.people, self.message = False, 0, message
            self._save()

    def share(self, kind, choice=None, **more):
        """The tracker calls this after each change of its list."""
        with self.tracker.lock:
            if not self.joined:
                return
            if choice is not None:
                more["pick"] = self._pick(choice)
            self._number += 1
            self.pending.append({"type": kind, "n": self._number, **more})
            self._save()

    def _warn_about(self, runes):
        """What the host chose, to warn everyone about. The host's own tracker knows it already."""
        runes = {n for n in runes if isinstance(n, str)} & NAMES if isinstance(runes, (list, tuple)) else set()
        if runes != self.tracker.party_warn:
            self.tracker.party_warn = runes
            self.tracker.changed = True

    def _pick(self, choice):
        """What the others get to see of a choice: names, and the walls around it. Lengths are the relay's limits."""
        names = [self.tracker.name(rune) for rune in choice["carried"]]
        pick = {"id": choice["id"], "carried": [n and n[:40] for n in names][:10]}
        if "loot" in choice:
            pick["loot"] = choice["loot"][:100]
        if choice.get("runes"):
            pick["runes"] = [n[:40] for n in choice["runes"]][:10]
        if choice.get("remnant"):
            pick["remnant"] = choice["remnant"]
        for key in ("slots", "elsewhere"):
            if choice.get(key):
                pick[key] = choice[key][:100]
        if choice.get("spot"):
            pick["spot"] = choice["spot"]
        return pick

    def run(self):
        """Stays connected while there is a party. Never returns."""
        wait = 1
        while True:
            turn, code = self._turn, self.code
            if not code:
                wait = 1
                time.sleep(.1)
                continue
            try:
                self._talk(turn, code)
            except ConnectionClosed as e:
                self._closed(turn, e.rcvd.code if e.rcvd else None)
            except (OSError, WebSocketException):
                if not self.joined:
                    self.message = "Can't reach the party relay, trying again"
            except Exception as e:      # the tracker itself still works
                traceback.print_exc()
                self.message = f"Party mode failed: {e}"
            if self.online:
                wait = 1
            self.online = False
            until = time.monotonic() + wait
            while turn == self._turn and time.monotonic() < until:
                time.sleep(.1)
            wait = min(2 * wait, LONGEST_WAIT) if turn == self._turn else 1

    def _talk(self, turn, code):
        address = f"{self.relay.replace('http', 'ws', 1)}/party/{code}"
        secure = ssl.create_default_context(cafile=certifi.where()) if address.startswith("wss") else None
        with connect(address, ssl=secure, open_timeout=10, close_timeout=2, max_size=2 ** 18,
                     user_agent_header="expedition-loot-overlay/1.0") as relay:
            relay.send(json.dumps({"type": "hello", "member": self.member, "create": self.create, "spots": True,
                                   "blasts": True}))
            sent, warned, placed, state = 0, None, [], None
            while turn == self._turn:
                with self.tracker.lock:
                    waiting = [c for c in self.pending if c["n"] > sent]
                for change in waiting:
                    relay.send(json.dumps(change))
                    sent = change["n"]
                warn = sorted(self.tracker.warn)
                if self.host and self.joined and warn != warned:
                    relay.send(json.dumps({"type": "warn", "runes": warn}))
                    warned = warn
                if self.host and self.joined:
                    with self.tracker.lock:
                        blasts, now = [json.dumps(b) for b in self.tracker.blasts][:MAX_BLASTS], self.tracker.fired
                    for i, blast in enumerate(blasts):
                        if placed[i:i + 1] != [blast]:
                            relay.send(f'{{"type": "blast", "at": {i}, "blast": {blast}}}')
                    if state != (len(blasts), now):
                        state = len(blasts), now
                        relay.send(json.dumps({"type": "blasts", "count": state[0], "fired": now}))
                    placed = blasts
                try:
                    answer = relay.recv(timeout=.1)
                except TimeoutError:
                    continue
                self._received(turn, json.loads(answer))

    def _received(self, turn, answer):
        picks = checked(answer["picks"])
        with self.tracker.lock:
            if turn != self._turn:
                return
            host = bool(answer["host"])
            first, self.joined = not self.joined, True
            if first and self.create:
                for choice in self.tracker.choices:
                    self.share("pick", choice)
            elif first:
                self.aside = self.tracker.put_aside()
            acked = answer.get("ack") or 0
            left = [c for c in self.pending if c["n"] > acked]
            if first or host != self.host or len(left) != len(self.pending):
                self.host, self.pending, self.create = host, left, False
                self._save()
            self._warn_about(() if host else answer.get("warn"))
            self.tracker.party_blasts = None if host else (checked_blasts(answer.get("blasts")), answer.get("fired") is True)
            self.tracker.show(replay(picks, self.pending), first)
            self.online, self.people, self.message = True, int(answer["people"]), None

    def _closed(self, turn, reason):
        with self.tracker.lock:
            if turn != self._turn:
                return
            if reason == TAKEN:
                self.code = new_code()
                self._save()
            elif reason in STOPPED:
                self.leave("The party has ended" if reason == 4004 and self.joined else STOPPED[reason])

    def begin(self):
        if self.relay:
            threading.Thread(target=self.run, daemon=True).start()
