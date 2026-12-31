# Relay

A small Cloudflare Worker that keeps the trackers of one party in step. It holds each party's list of picks: names of
carried runes, loot names, the runes in the remnant, and a tiny outline of the map's walls around it. It also holds
the names of the runes the host wants everyone warned about, and where the host placed explosives on the map. No screenshots,
and no names of people.

It also keeps one copy of poe.ninja's prices for all trackers, at `/prices?league=NAME`. poe.ninja is asked only when
a tracker wants a league whose copy is an hour old, and sees this project's GitHub page as the contact.

## Put it online

One person does this once, with a free Cloudflare account.

1. Create an account at [dash.cloudflare.com/sign-up](https://dash.cloudflare.com/sign-up). It needs no payment card.
2. Open **Workers & Pages**, then **Create application**, choose **GitHub**, and pick this repository.
3. Set the name to `expedition-relay` and the root directory to `relay` (it can be under advanced settings).
   Keep the deploy command `npx wrangler deploy`.
4. Press **Save and Deploy**. The address it shows ends in `.workers.dev`. Opening it says "Expedition tracker relay".

After that, every change to `relay` on the main branch goes online by itself.

## Limits

The address is public, so the relay protects itself: party codes have 8 random characters, one address can connect 20
times a minute, a party holds 8 people and 100 picks, and a party nobody uses for 7 days is deleted. The free plan has
a daily limit. When it is used up, party mode and new prices stop until midnight UTC, and nothing is charged.

## Try it on your own computer

    npm install
    npx wrangler dev

The tests start a relay by themselves: `pip install pytest websockets`, then `python -m pytest tests/test_relay.py` in
the main folder. They are skipped without Node.
