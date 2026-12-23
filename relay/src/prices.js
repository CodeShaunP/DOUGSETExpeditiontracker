// One copy of poe.ninja's prices for all trackers, as https://poe.ninja/docs/api asks of desktop programs.
//
// GET /prices?league=NAME answers {leagues, age, types: {type: {items: {name: value}, rates, icons}}}.
// `age` is in seconds. Values are in the currency whose rate is 1. A league without prices has no types.
// poe.ninja is only asked when a tracker wants a league and its copy is an hour old. While poe.ninja
// can't be reached, the old copy is handed out with its age.
import { DurableObject } from "cloudflare:workers";

const NINJA = "https://poe.ninja/poe2/api/economy/";
const AGENT = "expedition-tracker (+https://github.com/CodeShaunP/DOUGSETExpeditiontracker)";
const TYPES = ["Currency", "Runes", "Expedition", "Verisium", "Ritual", "Fragments", "Abyss", "UncutGems",
  "LineageSupportGems", "Essences", "SoulCores", "Idols", "Delirium", "Breach", "Forgemarks"];
const HOUR = 3600_000;       // the prices themselves change about once an hour

export class Prices extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.busy = new Map();
    this.ninja = env.NINJA ?? NINJA;            // the tests use another site and a shorter hour
    this.keep = Number(env.KEEP_MS ?? HOUR);
  }

  async fetch(request) {
    const league = new URL(request.url).searchParams.get("league") ?? "";
    const leagues = await this.copy("leagues", (old) => this.leagues(old));
    if (!leagues.value) return new Response("Can't reach poe.ninja\n", { status: 503 });
    const names = leagues.value.names;
    // Only leagues that exist are looked up, so nobody can make this ask poe.ninja for anything else.
    if (!names.includes(league)) return Response.json({ leagues: names, age: 0, types: {} });
    const prices = await this.copy(`prices ${league}`, (old) => this.prices(league, old));
    if (!prices.value) return new Response("Can't reach poe.ninja\n", { status: 503 });
    const types = Object.entries(prices.value).map(([type, { etag, ...rest }]) => [type, rest]);
    const age = Math.floor((Date.now() - prices.time) / 1000);
    return Response.json({ leagues: names, age, types: Object.fromEntries(types) });
  }

  // The stored copy {time, value}, renewed first if it is due. Everyone who asks meanwhile waits for the same one.
  copy(key, load) {
    if (!this.busy.has(key)) this.busy.set(key, this.renew(key, load).finally(() => this.busy.delete(key)));
    return this.busy.get(key);
  }

  async renew(key, load) {
    const old = await this.ctx.storage.get(key), now = Date.now();
    if (old && now < old.next) return old;
    let copy;
    try {
      copy = { value: await load(old?.value), time: now, next: now + this.keep, failures: 0 };
    } catch (e) {
      console.error(`${key}: ${e}`);
      const failures = old?.failures ?? 0;
      // Tried again after 5 minutes, then 10, 20, 40 and every hour.
      copy = { ...old, next: now + Math.min(this.keep / 12 * 2 ** failures, this.keep), failures: failures + 1 };
    }
    await this.ctx.storage.put(key, copy);
    return copy;
  }

  async leagues(old) {
    const answer = await this.ask("leagues", old?.etag);
    if (answer.status === 304) return old;
    return { names: (await answer.json()).map(({ id }) => id), etag: answer.headers.get("ETag") };
  }

  async prices(league, old) {
    const types = {};
    for (const type of TYPES) {
      const query = new URLSearchParams({ league, type });
      const answer = await this.ask(`exchange/current/overview?${query}`, old?.[type]?.etag);
      if (answer.status === 304) types[type] = old[type];
      else if (answer.status !== 404)        // 404: nothing there for this league
        types[type] = { ...overview(await answer.json()), etag: answer.headers.get("ETag") };
    }
    return types;
  }

  async ask(path, etag) {
    const headers = { "User-Agent": AGENT, ...(etag && { "If-None-Match": etag }) };
    const answer = await fetch(this.ninja + path, { headers, signal: AbortSignal.timeout(10_000) });
    if (answer.ok || answer.status === 404 || (etag && answer.status === 304)) return answer;
    throw new Error(`${path} answered ${answer.status}`);
  }
}

// Item prices in the primary currency, and how much of each currency one of it buys.
function overview({ items, lines, core }) {
  const names = new Map(items.map(({ id, name }) => [id, name]));
  const priced = lines.filter(({ id, primaryValue }) => names.has(id) && primaryValue);
  return {
    items: Object.fromEntries(priced.map(({ id, primaryValue }) => [names.get(id), primaryValue])),
    rates: { ...core.rates, [core.primary]: 1 },
    icons: Object.fromEntries((core.items ?? []).map(({ id, image }) => [id, image])),
  };
}
