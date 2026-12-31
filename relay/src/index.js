// Shares one party's picks between its trackers. Each party code is one Durable Object.
//
// A tracker opens wss://…/party/CODE and says hello:
//   {type: "hello", member: "<secret id>", create: true or false, spots: true, blasts: true}
// Then it may send these, each with a number `n` that the answer repeats as `ack`:
//   {type: "pick", pick: {id, carried, runes, loot, remnant, slots, elsewhere, spot}}   adds a pick, or changes it
//   {type: "update", pick: {id, carried, runes, loot, spot}}   changes a pick only if it is still there
//   {type: "remove", id}
//   {type: "clear", ids}                                  only from the host, who created the party
//   {type: "warn", runes}                                 only from the host: runes to warn everyone about
//   {type: "blast", at, blast: {area, at: [x, y], spot} or null}      only from the host: explosive number `at`, from 0
//   {type: "blasts", count, fired}                        only from the host: how many there are, and if they went off
// `runes` of a pick are all runes of the combination, `carried` the ones that go on to the next remnant.
// `slots` are the places of the carried runes, `elsewhere` the ids of picks known to be in another remnant.
// After every change everyone gets {type: "list", picks, people, host, warn}.
// A spot is a tiny drawing of the map's walls around the remnant. Trackers up to 1.1.3 don't know spots,
// so only those that say so in their hello get them. The same goes for the host's explosives, `blasts` and `fired`.
import { DurableObject } from "cloudflare:workers";
export { Prices } from "./prices.js";

const CODE = /^\/party\/([2-9A-HJ-NP-Z]{8})$/;
const MAX_PEOPLE = 8, MAX_SOCKETS = 16, MAX_PICKS = 100, MAX_MESSAGE = 8192, MAX_SPOT = 1500, MAX_BLASTS = 60;
const MAX_MESSAGES = 200, PER_MS = 10_000;      // from one connection
const KEEP_MS = 7 * 24 * 3600 * 1000;           // an unused party is forgotten after this

const CLOSE = { bad: 4000, replaced: 4001, unknown: 4004, busy: 4008, taken: 4009, full: 4010 };

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === "/") return new Response("Expedition tracker relay\n");
    const visitor = request.headers.get("CF-Connecting-IP") ?? "local";
    if (path === "/prices") {
      if (request.method !== "GET") return new Response("Only GET\n", { status: 405 });
      const { success } = await env.CONNECTS.limit({ key: `prices ${visitor}` });
      if (!success) return new Response("Too many tries, wait a minute\n", { status: 429 });
      return env.PRICES.get(env.PRICES.idFromName("all")).fetch(request);
    }
    const code = path.match(CODE)?.[1];
    if (!code) return new Response("Not found\n", { status: 404 });
    if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket")
      return new Response("Expected a WebSocket\n", { status: 426 });
    const { success } = await env.CONNECTS.limit({ key: visitor });
    if (!success) return new Response("Too many tries, wait a minute\n", { status: 429 });
    return env.PARTY.get(env.PARTY.idFromName(code)).fetch(request);
  },
};

export class Party extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.rates = new WeakMap();
    ctx.blockConcurrencyWhile(async () => {
      this.party = await ctx.storage.get("party");      // {host, picks, warn, blasts, fired}, or nothing
    });
  }

  fetch() {
    if (this.ctx.getWebSockets().length >= MAX_SOCKETS) return new Response("Party is full\n", { status: 429 });
    const [client, server] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(server);
    return new Response(null, { status: 101, webSocket: client });
  }

  webSocketMessage(socket, data) {
    if (typeof data !== "string" || data.length > MAX_MESSAGE) return socket.close(CLOSE.bad, "Bad message");
    if (this.tooFast(socket)) return socket.close(CLOSE.busy, "Too many messages");
    let message;
    try {
      message = JSON.parse(data);
    } catch {}
    if (!message || typeof message !== "object") return socket.close(CLOSE.bad, "Bad message");
    const member = socket.deserializeAttachment()?.member;
    if (!member) return this.hello(socket, message);
    if (!this.party) return socket.close(CLOSE.unknown, "No such party");
    this.change(member, message);
    this.send(socket, Number.isSafeInteger(message.n) ? message.n : undefined);
  }

  webSocketClose(socket) {
    try {
      socket.close();        // without this the other side waits for an answer
    } catch {}
    this.send();
  }

  webSocketError() {
    this.send();
  }

  async alarm() {
    if (this.people().size) return this.ctx.storage.setAlarm(Date.now() + KEEP_MS);
    this.party = undefined;
    await this.ctx.storage.deleteAll();
  }

  hello(socket, { type, member, create, spots, blasts }) {
    if (type !== "hello" || typeof member !== "string" || !/^[0-9a-f]{32}$/.test(member))
      return socket.close(CLOSE.bad, "Bad hello");
    if (!this.party && !create) return socket.close(CLOSE.unknown, "No such party");
    if (this.party && create && this.party.host !== member) return socket.close(CLOSE.taken, "Code is taken");
    const people = this.people();
    if (!people.has(member) && people.size >= MAX_PEOPLE) return socket.close(CLOSE.full, "Party is full");
    // A connection that was lost can look open here for a while.
    for (const old of this.ctx.getWebSockets())
      if (old !== socket && old.deserializeAttachment()?.member === member) {
        old.serializeAttachment(null);
        old.close(CLOSE.replaced, "Connected again");
      }
    if (!this.party) {
      this.party = { host: member, picks: [] };
      this.save();
    }
    this.ctx.storage.setAlarm(Date.now() + KEEP_MS);
    socket.serializeAttachment({ member, spots: spots === true, blasts: blasts === true });
    this.send();
  }

  change(member, { type, pick, id, ids, runes, at, blast, count, fired }) {
    const picks = this.party.picks;
    if (type === "pick" || type === "update") {
      const elsewhere = isList(pick?.elsewhere, MAX_PICKS, (other) => isText(other, 32)) ? pick.elsewhere : [];
      pick = clean(pick);
      if (!pick) return;
      let at = picks.findIndex((p) => p.id === pick.id);
      if (type === "update") {
        if (at < 0) return;
        const { remnant, slots, spot, runes } = picks[at];
        picks[at] = { ...pick, remnant, slots, spot: pick.spot ?? spot, runes: pick.runes ?? runes };
      } else {
        // Someone else may have picked in the same remnant already. Each counts once.
        if (at < 0) at = picks.findIndex((p) => !elsewhere.includes(p.id) && sameRemnant(p, pick));
        if (at >= 0) picks[at] = { ...pick, spot: pick.spot ?? picks[at].spot };        // the remnant didn't move
        else if (picks.length < MAX_PICKS) picks.push(pick);
        else return;
      }
    } else if (type === "remove") {
      this.party.picks = picks.filter((p) => p.id !== id);
    } else if (type === "clear" && member === this.party.host && Array.isArray(ids)) {
      this.party.picks = picks.filter((p) => !ids.includes(p.id));
    } else if (type === "warn" && member === this.party.host && isList(runes, 50, (name) => isText(name, 40))) {
      this.party.warn = runes;
    } else if (type === "blast" && member === this.party.host) {
      const blasts = (this.party.blasts ??= []);
      if (!Number.isInteger(at) || at < 0 || at > blasts.length || at >= MAX_BLASTS) return;
      blasts[at] = cleanBlast(blast);
    } else if (type === "blasts" && member === this.party.host && Number.isInteger(count) && count >= 0) {
      this.party.blasts = (this.party.blasts ?? []).slice(0, count);
      this.party.fired = fired === true;
    } else return;
    this.save();
  }

  save() {
    this.ctx.storage.put("party", this.party);
  }

  sockets() {
    return this.ctx.getWebSockets().filter((s) => s.readyState === WebSocket.OPEN && s.deserializeAttachment()?.member);
  }

  people() {
    return new Set(this.sockets().map((s) => s.deserializeAttachment().member));
  }

  // The list for everyone. `ack` goes to the one whose message it answers.
  send(sender, ack) {
    if (!this.party) return;
    const withSpots = this.party.picks.map(({ remnant, slots, ...rest }) => rest);
    const without = withSpots.map(({ spot, ...rest }) => rest);
    const people = this.people().size, { warn, blasts, fired } = this.party;
    for (const socket of this.sockets()) {
      const { member, spots, blasts: knowsBlasts } = socket.deserializeAttachment();
      const host = member === this.party.host, picks = spots ? withSpots : without;
      try {
        socket.send(JSON.stringify({
          type: "list", picks, people, host, warn, ack: socket === sender ? ack : undefined,
          ...(knowsBlasts && { blasts, fired }),
        }));
      } catch {}        // it is closing
    }
  }

  tooFast(socket) {
    const now = Date.now();
    let rate = this.rates.get(socket);
    if (!rate || now - rate.since > PER_MS) this.rates.set(socket, (rate = { since: now, count: 0 }));
    return ++rate.count > MAX_MESSAGES;
  }
}

const isText = (value, longest) => typeof value === "string" && value.length <= longest;
const isList = (value, longest, check) => Array.isArray(value) && value.length <= longest && value.every(check);

// Only what a pick may hold, or nothing if it isn't one.
function clean(pick) {
  if (!pick || !isText(pick.id, 32) || !pick.id) return;
  if (!isList(pick.carried, 10, (name) => name === null || isText(name, 40))) return;
  const result = { id: pick.id, carried: pick.carried };
  if (isList(pick.runes, 10, (name) => isText(name, 40))) result.runes = pick.runes;
  if (isText(pick.loot, 100)) result.loot = pick.loot;
  if (isText(pick.spot, MAX_SPOT) && /^[A-Za-z0-9+/]+=*$/.test(pick.spot)) result.spot = pick.spot;
  if (isList(pick.remnant, 12, (row) => isList(row, 10, (name) => isText(name, 40)))) result.remnant = pick.remnant;
  if (isList(pick.slots, 10, (slot) => Number.isInteger(slot) && slot >= 0 && slot < 20)) result.slots = pick.slots;
  return result;
}

// An explosive's place on the host's map. The spot is only there for a few of them. Null for an unknown place.
function cleanBlast(blast) {
  const isPlace = (v) => typeof v === "number" && Math.abs(v) < 1e5;
  if (!blast || !Number.isSafeInteger(blast.area) || !isList(blast.at, 2, isPlace) || blast.at.length !== 2) return null;
  const result = { area: blast.area, at: blast.at };
  if (isText(blast.spot, MAX_SPOT) && /^[A-Za-z0-9+/]+=*$/.test(blast.spot)) result.spot = blast.spot;
  return result;
}

// A remnant is the runes of all its combinations, "" for one that wasn't recognized. A tooltip can hide
// a rune or a row from one player, so most rows have to be the same, not all. Two remnants
// can offer the same combinations and carry another slot. The tracker has the same rule, in tracker.py.
function sameRemnant({ remnant: a, slots: s = [] }, { remnant: b, slots: t = [] }) {
  if (!a?.length || !b?.length) return false;
  if (!s.every((slot) => t.includes(slot)) && !t.every((slot) => s.includes(slot))) return false;
  const left = [...b];
  let same = 0;
  for (const row of a) {
    const at = left.findIndex((other) => sameRow(row, other));
    if (at < 0) continue;
    left.splice(at, 1);
    same++;
  }
  return same / Math.max(a.length, b.length) >= 0.75;
}

function sameRow(a, b) {
  if (a.length !== b.length) return false;
  const known = a.filter((name, i) => name && b[i]);
  return known.length * 2 > a.length && a.every((name, i) => !name || !b[i] || name === b[i]);
}
