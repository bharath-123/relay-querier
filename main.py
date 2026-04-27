#!/usr/bin/env python3
"""Listen to payload_attributes SSE events from a beacon node and, on every
event, fetch the matching builder header from the ultrasound relay."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections import OrderedDict
from typing import Optional

import requests

BEACON_URL = "<URL>"
BEACON_API_KEY = "<API_KEY>"
RELAY_URL = os.environ.get("RELAY_URL", "https://bloxroute.max-profit.blxrbdn.com")
SLOTS_PER_EPOCH = 32
DUTIES_CACHE_MAX = 4
# payload_attributes typically fires at t=8s into the slot; delay so the
# relay has time to accept builder bids for the upcoming slot.
GET_HEADER_DELAY_S = 4.0

beacon_headers = {"X-API-Key": BEACON_API_KEY}
duties_cache: "OrderedDict[int, dict[int, str]]" = OrderedDict()


def fetch_proposer_duties(epoch: int) -> dict[int, str]:
    if epoch in duties_cache:
        duties_cache.move_to_end(epoch)
        return duties_cache[epoch]
    url = f"{BEACON_URL}/eth/v1/validator/duties/proposer/{epoch}"
    resp = requests.get(url, headers=beacon_headers, timeout=10)
    resp.raise_for_status()
    mapping = {int(d["slot"]): d["pubkey"] for d in resp.json()["data"]}
    duties_cache[epoch] = mapping
    while len(duties_cache) > DUTIES_CACHE_MAX:
        duties_cache.popitem(last=False)
    return mapping


def pubkey_for_slot(slot: int) -> Optional[str]:
    duties = fetch_proposer_duties(slot // SLOTS_PER_EPOCH)
    return duties.get(slot)


def fetch_and_print_header(slot: int, parent_hash: str, pubkey: str) -> None:
    url = f"{RELAY_URL}/eth/v1/builder/header/{slot}/{parent_hash}/{pubkey}"
    t0 = time.time()
    try:
        resp = requests.get(url, timeout=5)
    except requests.RequestException as e:
        print(f"\n[slot {slot}] relay request failed: {e}", flush=True)
        return
    elapsed_ms = (time.time() - t0) * 1000
    print(
        f"\n[slot {slot}] parent={parent_hash[:10]}... pubkey={pubkey[:10]}... "
        f"status={resp.status_code} {elapsed_ms:.0f}ms bytes={len(resp.content)}",
        flush=True,
    )
    sys.stdout.buffer.write(resp.content)
    sys.stdout.buffer.write(b"\n")
    sys.stdout.flush()


def handle_payload_attributes(event: dict) -> None:
    inner = event["data"]
    slot = int(inner["proposal_slot"])
    parent_hash = inner["parent_block_hash"]
    pubkey = pubkey_for_slot(slot)
    if pubkey is None:
        print(f"[slot {slot}] no proposer duty found", flush=True)
        return

    timer = threading.Timer(
        GET_HEADER_DELAY_S, fetch_and_print_header, args=(slot, parent_hash, pubkey)
    )
    timer.daemon = True
    timer.start()


def stream_events() -> None:
    url = f"{BEACON_URL}/eth/v1/events?topics=payload_attributes"
    sse_headers = {**beacon_headers, "Accept": "text/event-stream"}
    with requests.get(url, headers=sse_headers, stream=True, timeout=None) as r:
        r.raise_for_status()
        print(f"connected to {url}", flush=True)
        event_type: Optional[str] = None
        for raw in r.iter_lines(decode_unicode=True):
            if raw is None or raw.startswith(":"):
                continue
            if raw == "":
                event_type = None
                continue
            if raw.startswith("event:"):
                event_type = raw[6:].strip()
            elif raw.startswith("data:") and event_type == "payload_attributes":
                payload = raw[5:].strip()
                try:
                    handle_payload_attributes(json.loads(payload))
                except Exception as e:
                    print(f"error handling event: {e}", flush=True)


def main() -> None:
    while True:
        try:
            stream_events()
        except requests.RequestException as e:
            print(f"stream error: {e}; reconnecting in 2s", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    main()
