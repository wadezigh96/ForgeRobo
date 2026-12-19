# RoboPassport — Robot Identity and Memory subnet

**Every robot gets a passport: a signed identity, a tamper-evident memory,
and owner-set action limits — so a subnet can reward only work it can verify.**

RoboPassport is a working prototype for the Konnex **Robot Identity and
Memory** RFP category. A robot (miner) executes tasks and submits *memory
episodes*: the signed task instruction, a compact sensor summary, the
execution outcome, and the spend charged against owner policy — each
episode sequence-numbered, category-tagged, key-versioned, and
hash-chained to the previous one. An independent validator scores every
episode 0–100 (identity/signature, chain continuity, anti-replay,
instruction–outcome consistency, policy compliance) and only accepted
episodes advance the chain. Signed checkpoints anchor the chain head
periodically, and the whole history can be exported as a JSON proof
bundle that a third party verifies offline. Tampering, replay (including
cross-robot and duplicate-task claims), sequence gaps, fake genesis,
stale keys after rotation, over-limit spend, and revoked identities are
rejected with named reasons.

![Architecture](docs/architecture.svg)

## Run it (30 seconds, Python 3.10+, standard library only)

```bash
python3 demo.py                          # honest work vs attacks, rotation,
                                         # proof export, checkpoint resume
python3 -m unittest discover -s tests    # 94 tests
```

Demo output (deterministic, abridged):

```text
== Honest work (delivery + inspection, checkpoint every 2) ==
honest robot-01-ep001 [delivery]   score=100  ACCEPTED  -
honest robot-01-ep002 [delivery]   score=100  ACCEPTED  -
honest robot-01-ep003 [delivery]   score=100  ACCEPTED  -
honest robot-01-ep004 [inspection] score=100  ACCEPTED  -
checkpoints signed at seq: [2, 4]

== Attacks ==
attack: tampered outcome           score= 10  REJECTED  signature does not match ...
attack: replay episode             score= 55  REJECTED  sequence gap/fork ...; replay
attack: cross-robot replay         score= 55  REJECTED  signature does not match ...; replay
attack: over-limit spend           score= 69  REJECTED  policy: spend 99 exceeds per-task limit 30
attack: revoked identity           score= 69  REJECTED  identity unknown or revoked

== Key rotation mid-chain ==
honest robot-01-ep006 [key v2]     score=100  ACCEPTED  -
attack: stale key after rotation   score= 69  REJECTED  stale key version 1 (current 2); ...
honest robot-01-ep007 [key v2]     score=100  ACCEPTED  -

== Offline proof export + third-party verification ==
proof bundle: 6 episodes, 3 checkpoints, head 88a7b5aa2472...
offline verification: valid=True episodes_checked=6 checkpoints_checked=3
  policy_checked=True spend_by_category={'delivery': 29, 'inspection': 3}

== Fresh validator resumes from checkpoint ==
seeded from checkpoint seq=4 spent_today=26 by_category={'delivery': 23, 'inspection': 3}
resumed robot-01-ep006             score=100  ACCEPTED  -
resumed robot-01-ep007             score=100  ACCEPTED  -
```

## How it works

1. **Owner registers the robot** in the identity registry and sets policy:
   per-task spend limit, daily limit, **per-category daily limits**
   (e.g. `delivery` vs `inspection` buckets), kill switch. Keys can be
   rotated; identities can be revoked.
2. **Robot executes a task** (prototype: deterministic warehouse
   simulator, delivery + inspection workloads) and emits a signed episode
   binding sequence, category, key version, instruction + sensor summary
   + outcome + spend + previous episode hash + unique nonce.
3. **Validator scores independently.** It keeps its own per-robot view of
   chain head, last sequence/day, and seen episode ids/nonces, plus a
   subnet-global set of rewarded task ids — so a second (sybil) identity
   cannot claim the same task again, and rewriting history, skipping
   episodes, or replaying old work is detectable without trusting the
   miner. (Task ids are assumed subnet-global; a deployment that reuses
   them per robot must namespace them first.) Malformed episodes (wrong
   types including unhashable/bool/NaN, oversized or deeply branched
   payloads) are rejected structurally before any hashing, never crash
   the validator. Registering an identity alone grants nothing: the
   validator operator must also configure a policy for that robot.
4. **Only accepted work counts.** Rejected episodes never advance the
   chain, never charge policy, and score below the acceptance threshold.
5. **Checkpoints anchor progress.** Every N episodes the robot signs a
   checkpoint (head hash, sequence, day, cumulative spend total + per
   category, hash-linked to the previous checkpoint). A fresh validator
   seeds from a checkpoint instead of replaying from genesis — without
   resetting or lowering daily/category budgets, with rollback to an
   older checkpoint rejected, and with reseeding an already-advanced
   validator from a forked checkpoint refused.
6. **Proofs verify offline.** `export_proof()` writes a JSON bundle (full
   chain or anchored at a checkpoint); `verify_proof()` recomputes
   hashes, signatures per key version, checkpoint linkage/spend, outcome
   consistency, and policy spend from scratch. The verifier pins the
   public identity record out-of-band — a bundle carrying its own trust
   root would prove nothing, and fabricated-identity bundles are
   rejected against the pinned fingerprints. Empty proofs (no episodes,
   no anchor) are invalid; the policy snapshot inside a bundle is
   unsigned and informational only — `policy_checked` means spend was
   recomputed against the verifier-supplied limits, not that the bundle
   snapshot or the current kill-switch state was trusted.

### Key rotation and revocation semantics

- Live validation accepts only the **current** key version: rotation cuts
  off a compromised old key for new work, and a stale-key episode is
  rejected with a named reason. Already-accepted history spanning a
  rotation still verifies offline against its recorded key versions.
- Seeding a validator from a pre-rotation checkpoint requires an
  explicit `allow_historical=True` trust decision.
- Revocation is a **tombstone**: a revoked robot id can never be
  re-registered or rotated; a replacement robot gets a new id.
- Secrets must be at least 16 bytes (empty/short HMAC secrets are
  forgeable), and rotation cannot reuse any previous secret.
- Ids (robot/owner/episode/task/nonce) use a safe charset
  (`[A-Za-z0-9._:-]`, ≤128 chars) so they cannot spoof log lines or
  other identities with whitespace/control characters. Registry and
  chain APIs return redacted/deep-copied snapshots: mutating a returned
  identity, episode, checkpoint, or policy object does not rewrite
  stored state, and the validator copies each policy at construction.

## Why this complements Konnex core (and where it overlaps)

Konnex explicitly funds this category (Robot Identity and Memory) and
its Phase 1 mainnet hardens identity/task registries — so a bare robot
ID registry would duplicate core. RoboPassport's differentiator is the
owner-policy layer on top of identity: per-task/daily/per-category
spend limits, kill switch, hash-chained episodic memory with signed
checkpoints, subnet-global duplicate-task rejection, and offline-
verifiable proof bundles. Identity here is the anchor; the product is
provable, owner-bounded robot history that validators can reward
without trusting the operator's logs.

## Mapping to Konnex Proof-of-Physical-Work

| Konnex PoPW element | RoboPassport episode field |
|---|---|
| Signed task instruction + hash | `instruction`, bound into the signed episode hash |
| Policy execution trace | `spend_units` + `category` checked against per-task/daily/category policy + kill switch |
| Sensor bundle | `sensor_summary` (distance, battery, collisions, gripper, lidar) |
| Independent validator score | `Validator.validate()` → 0–100 with per-check reasons |
| Miner / validator roles | `WarehouseRobot` (miner) / `Validator` (subnet validator) |
| Anchored progress | signed `Checkpoint` every N episodes; validator resume + partial proofs |

## Roadmap to Konnex testnet

1. Replace prototype HMAC episode auth with Ed25519 robot keys
   (secure element / TEE attestation where hardware allows). This also
   removes the offline-proof caveat below: verification then needs only
   the public key.
2. Package miner and validator against the Konnex SDK (Python/CLI/HTTP):
   register the subnet workload schema, submit episodes as tasks, publish
   validator scores and checkpoints on-chain; day comes from chain time.
3. Replace the grid simulator with a real sensor bundle schema
   (hashed raw bundles off-chain, summaries + hashes on-chain).
4. Fleet mode: many robots under one owner policy, per-robot sub-limits,
   shared allowlists — the same guard pattern, at fleet scale.

## Honest limits

- **Simulation, not a physical robot.** The warehouse robot is a
  deterministic grid simulator; no hardware, ROS, or real sensors yet.
  Sensor summaries are miner-reported; the validator checks internal and
  geometric consistency (e.g. distance cannot be understated below the
  shelf→drop leg), which is not a substitute for attested sensing.
- **Prototype cryptography.** Episode authentication is HMAC-SHA256 with
  a shared secret so the demo runs on the standard library alone.
  Production requires asymmetric keys (Ed25519) and attestation; do not
  use this code to secure real robots or funds. Consequence: offline
  proof verification in this prototype needs the verification secret
  handed over through a trusted channel (bound to the registered
  fingerprint); the bundle itself never contains secrets, and with
  Ed25519 only the public key is needed. Anyone holding that secret —
  or the in-process registry, which holds every robot's secret — can
  also *forge* episodes, rotate/revoke identities, and export keys:
  `owner_id` is an identifier, not a credential, and miner/validator
  separation here is role simulation in one trusted process, not
  process isolation. Production needs authenticated owner channels and
  asymmetric keys so verifiers cannot sign.
- **Not connected to Konnex testnet yet.** Miner/validator roles mirror
  the subnet shape locally; SDK integration is roadmap step 2.
- Validator state is in-memory. Checkpoints let a fresh validator resume
  safely, but seen task ids before a checkpoint are not recoverable from
  the checkpoint alone (episode replay is still blocked by
  sequence/head continuity; re-claiming an old task id after seeding
  needs full history or a future task-set commitment). A deployed
  validator persists state, and multiple validators must agree on scores.
- Episode `day` is miner-claimed in the prototype. The validator enforces
  monotonic days per robot and can pin its own clock
  (`current_day`/`advance_day`); on a real subnet the day comes from
  chain time. Miner-side and validator-side policy mirrors must reflect
  the same owner state (on-chain policy in production) — flipping only
  the robot's local kill switch does not stop a cheating miner.

## Layout

```text
robopassport/
  identity.py    register / rotate / revoke / verify, public identity export
  memory.py      hash-chained episodes, structural validation, checkpoints
  policy.py      per-task + daily + per-category limits, kill switch
  proof.py       proof bundle export/import, offline verification
  simulation.py  warehouse robot miner (delivery + inspection, deterministic)
  validator.py   PoPW-style scoring, anti-replay state, checkpoint seeding
demo.py          honest work vs attacks, rotation, proof, checkpoint resume
tests/           94 unit + attack tests (unittest, stdlib)
```

## License

Apache-2.0. See [LICENSE](LICENSE).
