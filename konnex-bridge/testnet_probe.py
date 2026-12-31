"""Konnex testnet read-only probe + weights payload anchoring proof.

What this proves (run it): the public Konnex testnet RPC answers, the
chain is syncing/finalising, and a SkillForge subnet-weights payload
hashes to a commitment that a validator would post. What it does NOT
do: post weights on-chain. That needs a registered validator hotkey,
stake/bond and subnet registration (Konnex SDK / btcli) — milestone 1
of the grant, deliberately not faked here. No keys, no transactions,
read-only JSON-RPC only.

Usage: python3 konnex-bridge/testnet_probe.py
Endpoint: wss://testnet-rpc1.konnex.world:39944 (docs.konnex.world);
the same host answers HTTPS JSON-RPC.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from konnex_bridge import subnet_weights  # noqa: E402

RPC = "https://testnet-rpc1.konnex.world:39944"


def rpc(method: str, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or []}).encode()
    req = urllib.request.Request(
        RPC, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        out = json.loads(resp.read())
    if "error" in out:
        raise RuntimeError(f"{method}: {out['error']}")
    return out["result"]


def main() -> int:
    health = rpc("system_health")
    chain = rpc("system_chain")
    version = rpc("system_version")
    finalized = rpc("chain_getFinalizedHead")
    header = rpc("chain_getHeader", [finalized])
    weights = subnet_weights({"pathfinder-pro": 97.7, "greedy-sorter": 52.5})
    payload = {"subnet": "skillforge", "weights": weights,
               "anchored_at_finalized_head": finalized}
    commitment = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()
    print(json.dumps({
        "rpc": RPC, "chain": chain, "version": version,
        "health": health, "finalized_head": finalized,
        "finalized_block_number": int(header["number"], 16),
        "weights_payload": payload,
        "weights_commitment_sha256": commitment,
        "posted_onchain": False,
        "why_not_posted": "needs registered validator hotkey + stake + "
                          "subnet registration via Konnex SDK (grant milestone 1)",
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
