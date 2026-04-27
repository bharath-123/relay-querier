# Relay `getHeader` Response Catalog

Observations from running [`main.py`](./main.py) against three mainnet MEV-Boost
relays. The script listens to `payload_attributes` SSE events from a beacon
node, derives the proposer pubkey via `/eth/v1/validator/duties/proposer/{epoch}`,
and calls `GET /eth/v1/builder/header/{slot}/{parent_hash}/{pubkey}` on each
relay 4s after the event fires (i.e. roughly slot boundary, since
`payload_attributes` lands ~t=8s into the slot on Prysm).

The caller is an unauthenticated, non-validator IP — i.e. a typical observer.

## Summary

| Relay | URL | Auth gate? | Typical responses observed |
|---|---|---|---|
| Ultrasound | `https://relay.ultrasound.money` | **IP allowlist** | `403` on every call |
| Titan Global | `https://global.titanrelay.xyz` | **Proposer-IP check** | `204` (no bid) and `401` (not the proposer) |
| bloXroute Max-Profit | `https://bloxroute.max-profit.blxrbdn.com` | None | `200` (with bid) or `204` (no bid) |
| Agnostic | `https://agnostic-relay.net` | None | `200` or `204` |
| Aestus | `https://aestus.live` | None (but explicit) | `200`, `400` "proposer not registered", or `502` (transient) |
| Flashbots | `https://boost-relay.flashbots.net` | None | `200` or `204` |

## Per-relay response messages

### Ultrasound — `https://relay.ultrasound.money`

Hard IP allowlist. Every request from a non-validator IP is rejected before any
slot/proposer logic runs.

#### `403 Forbidden` — every call
```json
{
  "code": 403,
  "message": "unknown ip, refusing to serve possible non-validator. if you believe this is mistaken, please contact us at https://t.me/ultrasoundrelay"
}
```
- 7/7 calls in a 90s sample, byte-identical body (161 B).
- Latency ~280–360 ms.
- Resolution: contact ultrasound on Telegram to allowlist the calling IP.

### Titan — `https://global.titanrelay.xyz`

No IP allowlist, but does check whether the caller is the registered proposer
for the slot. Two distinct error modes were observed depending on slot timing
and whether Titan had a bid:

#### `400 Bad Request` — when calling **before** Titan accepts bids for the upcoming slot
```
request for wrong slot. request slot: <slot>, bid slot: <slot - 1>
```
- Plain text body, 66 B.
- Seen consistently when `getHeader` was issued immediately on the
  `payload_attributes` event (no delay). Titan still had its previous slot's
  bid loaded and refused the request.
- Disappears entirely once a 4s delay (≈ slot boundary) is added.

#### `204 No Content` — relay has nothing to offer for the slot
- Empty body.
- Per spec: builder is unable to produce a valid header, MUST return 204.
- Observed at the start of test runs and intermittently for some slots.

#### `401 Unauthorized` — proposer-IP check fails
```
not the proposer! If you are the proposer please contact us at discord.gg/hnerZ7dhTk
```
- Plain text, 84 B.
- Fired by Titan when it has a bid for the slot but the requester's IP doesn't
  match the registered proposer's expected source.
- Latency ~230–290 ms.
- Resolution: be the proposer, or get IP allowlisted via Titan's Discord.

### bloXroute Max-Profit — `https://bloxroute.max-profit.blxrbdn.com`

No auth gating observed. Behaves to spec: returns `200` with a bid when one is
available for the slot, `204` otherwise.

#### `204 No Content` — most slots
- Empty body.
- Likely indicates the proposer for that slot didn't register with bloxroute
  (so no winning bid was recorded) — not an auth failure.
- Latency ~370–1600 ms.

#### `200 OK` — bloxroute won the auction for that proposer
- JSON body, ~1.9 kB.
- Shape: `{"version": "<fork>", "data": <SignedBuilderBid>}`. On mainnet at the
  time of testing the active fork is `fulu`.
- Real example fields (slot 14206433):
  - `version`: `"fulu"`
  - `value`: `"6356320647499899"` (wei)
  - `extra_data`: `0x506f776572656420627920626c6f58726f757465` → `"Powered by bloXroute"`
  - `block_number`: `"24972069"`
  - `gas_used`: `"3411625"` / `gas_limit`: `"60000000"`

In a 90s / 7-slot sample: 1 × 200, 6 × 204. Hit rate will track bloxroute's
share of registered proposers.

### Agnostic — `https://agnostic-relay.net`

No gating. Behaves cleanly to spec.

#### `200 OK` — bid available
- JSON `{"version": "<fork>", "data": <SignedBuilderBid>}`, ~1.9 kB.
- Builders observed: `extra_data="Cherokee-Ashburn"`, `"Ty For The Block"`.
- Latency ~270–360 ms.

#### `204 No Content` — no bid for this slot
- Empty body.

In a 90s / 7-slot sample: 5 × 200, 2 × 204 — the highest hit rate of the
no-gate relays alongside Flashbots.

### Aestus — `https://aestus.live`

No IP gating, but the proposer-registration check is **explicit** rather than
hidden behind a 204.

#### `400 Bad Request` — proposer not registered
```
proposer not registered
```
- Plain text, 23 B.
- Returned when the slot's proposer hasn't registered with Aestus. Other
  relays in this list silently 204 in the same situation.

#### `200 OK` — bid available
- JSON shape matches the spec but with **alphabetical key ordering** (e.g.
  `"data"` appears before `"version"` at the top level), unlike the other
  relays which preserve `version`-first ordering. Both are valid JSON; just
  worth knowing if you're doing byte-level diffs.
- Builder observed in this sample: `extra_data="Powered by bloXroute"`.

#### `502 Bad Gateway` — upstream error (transient)
```
upstream connect error or disconnect/reset before headers. reset reason: protocol error
```
- Plain text, 87 B. Envoy-style upstream error message.
- 4/7 calls in the test sample. The other relays returned valid responses for
  the exact same slots simultaneously, so this looks like an infrastructure
  blip on Aestus's side at test time, not steady-state behavior.

In a 90s / 7-slot sample: 1 × 200, 2 × 400, 4 × 502.

### Flashbots — `https://boost-relay.flashbots.net`

No gating. Highest hit rate of the relays tested.

#### `200 OK` — bid available
- JSON `{"version": "<fork>", "data": <SignedBuilderBid>}`, ~1.9–2.1 kB.
- Builder observed: `extra_data="MEV SearcherNet"` on every winning slot in
  the sample (one builder dominated bids during the test window).
- Latency ~310–390 ms.

#### `204 No Content` — no bid for this slot
- Empty body.

In a 90s / 7-slot sample: 6 × 200, 1 × 204.

## Cross-relay observation

For slot 14206457, three relays simultaneously returned different winning
bids — this is the expected outcome of MEV-Boost's relay-as-auctioneer design
(each relay runs its own bid pool):

| Relay | Bid value (wei) | Builder (`extra_data` decoded) |
|---|---:|---|
| Agnostic | 5,680,761,432,509,028 | "Ty For The Block" |
| Aestus | 5,680,735,644,467,312 | "Powered by bloXroute" |
| Flashbots | 6,665,840,502,538,299 | "MEV SearcherNet" |

The proposer's MEV-Boost client picks the highest bid across all relays it
queries — illustrating why running multiple relays matters for proposers.

## Status code reference (Builder API spec)

From [`builder-specs/apis/builder/header.yaml`](https://github.com/ethereum/builder-specs/blob/main/apis/builder/header.yaml):

| Code | Meaning |
|---|---|
| 200 | Header available — `{version, data: SignedBuilderBid}` |
| 204 | No header available for this slot |
| 400 | Invalid request (e.g. unknown parent hash) |
| 406 | `Accept` header negotiation failure |
| 500 | Internal relay error |

Codes `401` and `403` are **not** part of the Builder API spec — they are
relay-specific extensions for IP/proposer gating.

## Streaming bid feeds (WebSocket)

`getHeader` is the proposer-facing primitive. For observers/searchers/builders
that want to watch bids as they update, several relays publish a
**top-bid stream** over WebSocket. Access policies for these streams are
**different from `getHeader`** — sometimes inverted (the stream is open while
`getHeader` is gated), sometimes more restricted.

### Summary

| Relay | Stream? | Protocol | Endpoint | Auth |
|---|---|---|---|---|
| Ultrasound | Yes | WebSocket (SSZ) | `ws://relay-builders-{eu,us,jp}.ultrasound.money/ws/v1/top_bid` | **Open** |
| Titan | Yes | WebSocket | `…/builder/top_bid` on `global.titanrelay.xyz` | **Builder-tier**: `x-api-key` + ≥0.10% block-build share, ≥90% submit rate, ≥0.1 ETH collateral |
| bloXroute Max-Profit | Yes | WebSocket (JSON-RPC) | `wss://mev-eth.blxrbdn.com/ws` (subscribe `MEVBlockValue`) | **Paid Cloud-API** subscription |
| Agnostic | No (undocumented) | — | — | — |
| Aestus | Yes | WebSocket (SSZ) | `wss://{mainnet,eu,na}.aestus.live/relay/v1/builder/top_bid` | **Open** |
| Flashbots | No | — | — | — |

### Per-relay details

#### Ultrasound — open WebSocket (the inverse of its `getHeader` policy)

- Endpoints (regional): `ws://relay-builders-eu.ultrasound.money/ws/v1/top_bid`,
  `…-us…`, `…-jp…`. Note: unencrypted `ws://`, not `wss://`.
- No auth. The `getHeader` IP-allowlist does **not** apply here.
- SSZ-encoded `TopBidUpdate { timestamp_ms, slot, block_number, block_hash,
  parent_hash, builder_pubkey, fee_recipient, value }`.
- Server pings; client must pong. Persistent connections recommended.
- Pushed each time the top bid for a `(slot, parent_hash)` auction changes.
- For sub-1ms latency, ultrasound offers direct auction-host connections —
  contact via Telegram.
- Reference client: [github.com/ultrasoundmoney/top-bid-websocket-client](https://github.com/ultrasoundmoney/top-bid-websocket-client).
- Source: [github.com/ultrasoundmoney/relay-docs](https://github.com/ultrasoundmoney/relay-docs/blob/main/builders/top-bid-websocket.md).

#### Titan — WebSocket, builder-only

- Endpoint: `…/builder/top_bid` on `global.titanrelay.xyz` (WebSocket upgrade).
- `TopBidUpdate` schema matches Ultrasound's (Aestus mirrors this too).
- **More restricted than its `getHeader`**: requires `x-api-key`, plus active
  builder credentials (≥0.10% block-build share weekly, ≥90% submit rate,
  ≥0.1 ETH optimistic collateral). Effectively closed to non-builders.
- Source: [docs.titanrelay.xyz/builders/builder-integration](https://docs.titanrelay.xyz/builders/builder-integration).

#### bloXroute — paid Cloud-API stream

- Not on the relay host itself. Endpoint: `wss://mev-eth.blxrbdn.com/ws`,
  subscribe with `{"id":1,"method":"subscribe","params":["MEVBlockValue", {"include":[]}]}`.
- Requires `Authorization: <key>` header. Available only to bloXroute Cloud-API
  subscribers (paid).
- One stream covers both bloXroute relays (Max-Profit and Regulated),
  distinguished by a `relayType` field.
- Fields: `slotNumber, blockNumber, blockHash, blockValue, proposerFeeRecipient,
  gasUsed, builderPubkey, parentHash, timestampMs, relayType`.
- Source: [docs.bloxroute.com/eth/streams/mevblockvalue](https://docs.bloxroute.com/eth/streams/mevblockvalue).

#### Agnostic — no public stream documented

- Landing page links only the standard Flashbots `relay-specs` and the HTTP
  Data API. No WS/SSE/gRPC bid feed surfaced in docs, GitHub, or third-party
  pollers (e.g. `duoxehyon/block-bid-watcher` treats Agnostic as HTTP-poll).
- Treat as "no public stream" until a primary source surfaces.

#### Aestus — open WebSocket, Titan-compatible schema

- Endpoints: `wss://mainnet.aestus.live/relay/v1/builder/top_bid`, plus
  `wss://eu.aestus.live/...` and `wss://na.aestus.live/...`. Hoodi testnet
  mirrors at `hoodi.aestus.live`.
- No auth — described as "an open, public WebSocket endpoint."
- SSZ-encoded `TopBidUpdate`, **explicitly compatible with Titan's schema**, so
  one decoder works for both. Ultrasound's schema is field-equivalent.
- Aestus's docs note: proposers should still use HTTP `getHeader` for the
  full block bid; the WS is for builders/observers.
- Source: [aestus.live/docs/endpoints/websockets](http://aestus.live/docs/endpoints/websockets/).

#### Flashbots — no streaming bid feed

- Neither `docs.flashbots.net`, `relay-specs`, nor `mev-boost-relay`
  documents a WS/SSE/gRPC bid feed. The HTTP Data API
  (`/relay/v1/data/bidtraces/{builder_blocks_received,proposer_payload_delivered}`)
  is poll-only.
- Flashbots' own [`relayscan` bidcollect doc](https://github.com/flashbots/relayscan/blob/main/docs/2024-06_bidcollect.md)
  enumerates collection methods as `getHeader polling`, `Data API polling`, and
  "Ultrasound top-bid websocket" — implicitly confirming no Flashbots-native
  stream exists.

### Cross-cutting observations

- **Top-bid only**: no relay in this set publicly streams every incoming
  builder submission. bloXroute's `MEVBlockValue` is the closest to a
  multi-relay aggregate (covers Max-Profit + Regulated in one socket).
- **Schema convergence**: Ultrasound, Titan, and Aestus all use the same SSZ
  `TopBidUpdate` shape. Aestus explicitly cites Titan compatibility, so a
  single SSZ decoder handles all three.
- **Access-policy inversion**: Ultrasound and Aestus invert the gating —
  `getHeader` may be locked but the WS is open to anyone. Titan flips it —
  `getHeader` is proposer-IP-gated but the WS is **more** restricted
  (builder-tier only). bloXroute is paid regardless.
- **Practical takeaway** for an unauthenticated observer: Ultrasound + Aestus
  together cover three regions each and are free; that's likely the cheapest
  way to watch top-bid changes in real time across multiple relays.

## Operational notes

- **Timing matters.** `payload_attributes` events from Prysm fire near
  t=8s into the slot. Calling `getHeader` immediately produces Titan-style
  "wrong slot" errors because relays haven't yet accepted bids for slot `N`;
  they're still serving slot `N-1`. A ~4s delay puts the call at the slot
  boundary and resolves this cleanly.
- **`getHeader` is intended for the proposer's MEV-Boost client**, not for
  arbitrary observers. Two of three relays gate it accordingly. For
  observation/analytics, the relay **data API** (e.g.
  `/relay/v1/data/bidtraces/builder_blocks_received`,
  `/relay/v1/data/bidtraces/proposer_payload_delivered`) is the standard
  unauthenticated surface and is supported by all three relays here.
- **Multiple events per slot.** Beacon nodes may emit `payload_attributes`
  more than once per slot (on fork-choice updates). The current script
  fires a relay request per event, dispatched on a `threading.Timer` so the
  SSE loop keeps draining. Add slot-level deduplication if you only want
  one request per slot.
