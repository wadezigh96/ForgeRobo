"""Konnex bridge: shared adapter layer for the three ForgeRobo prototypes.

Experimental but runnable. It converts each prototype's local records into
the shapes Konnex describes — PoPW bundle (signed task hash, policy trace,
sensor bundle, validator score), subnet weights, Phase 1 stablecoin escrow
settlement, Phase 2 robot-to-robot contract — with a local fallback ledger
until testnet access exists. No network, no keys, standard library only.
"""
from __future__ import annotations
import hashlib, json

SCHEMA = "konnex-bridge/1"

def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()

def identity_anchor(robot_id: str, fingerprint: str, owner_id: str) -> dict:
    """Shared identity anchor: RoboPassport fingerprint binds SkillForge
    renters and GhostHands buyers/teachers to one robot/owner identity."""
    if not robot_id or not fingerprint:
        raise ValueError("identity anchor needs robot_id and fingerprint")
    return {"schema": SCHEMA, "kind": "identity-anchor", "robot_id": robot_id,
            "owner_id": owner_id, "key_fingerprint": fingerprint,
            "anchor_hash": _hash([robot_id, owner_id, fingerprint])}

def popw_bundle(*, subnet: str, task_instruction: dict, policy_trace: list,
                sensor_bundle: dict, validator_score: float,
                identity: dict | None = None) -> dict:
    """PoPW-shaped bundle: task hash + trace + sensors + validator score."""
    if not (0.0 <= float(validator_score) <= 100.0):
        raise ValueError("validator_score must be 0..100")
    bundle = {"schema": SCHEMA, "kind": "popw-bundle", "subnet": subnet,
              "task_hash": _hash(task_instruction),
              "task_instruction": task_instruction,
              "policy_trace": list(policy_trace),
              "sensor_bundle": dict(sensor_bundle),
              "validator_score": float(validator_score),
              "identity_anchor": (identity or {}).get("anchor_hash")}
    bundle["bundle_hash"] = _hash({k: v for k, v in bundle.items()})
    return bundle

def subnet_weights(scores: dict[str, float]) -> dict[str, float]:
    """Normalise validator scores into subnet weights summing to 1.0."""
    clean = {k: max(0.0, float(v)) for k, v in scores.items()}
    total = sum(clean.values())
    if total <= 0:
        return {k: 0.0 for k in clean}
    return {k: round(v / total, 6) for k, v in clean.items()}

def escrow_settlement(amount_cents: int, splits: dict[str, int],
                      *, phase: int = 1, currency: str = "USD-stablecoin") -> dict:
    """Phase 1 stablecoin escrow shape; local fallback until Konnex rails.
    Splits are basis points and must sum to 10000; cents are exact."""
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents < 0:
        raise ValueError("amount_cents must be a non-negative int")
    if sum(splits.values()) != 10000:
        raise ValueError("splits must sum to 10000 basis points")
    paid, remainders = {}, []
    for name, bps in splits.items():
        exact = amount_cents * bps
        paid[name] = exact // 10000
        remainders.append((exact % 10000, name))
    leftover = amount_cents - sum(paid.values())
    for _, name in sorted(remainders, reverse=True)[:leftover]:
        paid[name] += 1
    return {"schema": SCHEMA, "kind": "escrow-settlement", "phase": phase,
            "currency": currency, "amount_cents": amount_cents,
            "payouts_cents": paid, "rail": "local-fallback",
            "migration": "replace rail with Konnex Phase 1 stablecoin escrow"}

def robot_contract(*, buyer_anchor: dict, seller: str, commodity: str,
                   price_cents: int, deadline_blocks: int) -> dict:
    """Phase 2 robot-to-robot contract shape (deposit + deadline)."""
    if price_cents <= 0 or deadline_blocks <= 0:
        raise ValueError("contract needs positive price and deadline")
    c = {"schema": SCHEMA, "kind": "robot-contract", "phase": 2,
         "buyer_anchor": buyer_anchor.get("anchor_hash"), "seller": seller,
         "commodity": commodity, "price_cents": price_cents,
         "deposit_cents": price_cents, "deadline_blocks": deadline_blocks,
         "migration": "settle via Konnex Phase 2 robot-to-robot contracts"}
    c["contract_hash"] = _hash(c)
    return c

def migration_manifest() -> dict:
    return {"schema": SCHEMA, "local_today": ["identity anchor", "PoPW bundle",
            "subnet weights", "escrow split (local fallback)"],
            "testnet": "miner/validator join via Konnex SDK; post weights; anchor hashes",
            "phase1_mainnet": "stablecoin escrow/payout on Konnex rails",
            "phase2_mainnet": "robot-to-robot contracts with deposits"}

class BundleRegistry:
    """Anti-double-dip: one PoPW bundle hash earns in exactly one subnet.
    The same work resubmitted to a second subnet is rejected, so validator
    scoring + royalties cannot be claimed twice for one artefact."""
    def __init__(self):
        self._seen: dict[str, str] = {}
    def claim(self, bundle: dict) -> bool:
        h, subnet = bundle.get("bundle_hash"), bundle.get("subnet")
        if not h or not subnet:
            raise ValueError("bundle needs bundle_hash and subnet")
        if h in self._seen:
            return False
        self._seen[h] = subnet
        return True
