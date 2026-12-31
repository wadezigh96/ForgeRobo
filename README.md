<div align="center">

<img src="assets/logo.svg" alt="ForgeRobo emblem — a robot head over a forge flame inside a shield" width="96">

# ForgeRobo

**SkillForge — the hidden-exam licensing gate for robot skills**

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none%20(stdlib%20only)-brightgreen.svg)](#run-it)
[![Identity: Keccak-256 WOTS](https://img.shields.io/badge/identity-Keccak--256%20WOTS%20quantum--ready-orange.svg)](THREAT_MODEL.md)

[Architecture](#architecture) ·
[Threat model](THREAT_MODEL.md) ·
[Application](APPLICATION.md) ·
[Run it](#run-it)

</div>

**Publish a robot skill. Pass a hidden validator exam. Earn royalties every
time a robot rents it.**

Today every robot is reprogrammed for every job, by whoever owns it, from
scratch. A brilliant parcel-sorting policy built in Jakarta cannot help a
warehouse robot in Rotterdam. Robot intelligence does not travel.

SkillForge makes it travel. It is a Konnex subnet where robot skills are
publishable, testable, rentable goods:

1. **Miners publish skills** — a robot policy (sort parcels, inspect
   shelves, deliver goods) with a price per execution and a recorded hash
   of the exact policy code. Only the creator can version or revoke it.
2. **Validators run a hidden exam** — the skill is dropped into tasks
   generated from a secret seed, across two workload classes: **delivery**
   (pickup → dropoff) and **shelf inspection** (visit every checkpoint).
   It only sees what a real robot would sense: its position, its goal,
   nearby obstacles. Through its observation it cannot see the map, the
   task list, or the seed — trying to peek through the observation
   (including case variants like `FULL_MAP`) is recorded and fails the
   exam outright. Re-exams derive
   a fresh task set, so a memorised exam is worthless. Score 0–100:
   success, efficiency, safety (collisions hurt), consistency.
3. **Only licensed skills can be rented**, per workload class, and the
   license is bound to the hash of the examined code: swap the code and
   the license suspends itself until the new code passes a fresh exam.
   Fail — or cheat — and no robot can pay for it.
4. **Any robot rents per execution** and the royalty splits automatically:
   **creator 70% · validator 20% · subnet 10%**, rounded so no cent is
   ever created or destroyed, even on a 1-cent execution.
5. **Reputation is alive.** Every independent execution moves the skill's
   reputation; renting your own skill cannot. Let reputation collapse and
   the license is revoked automatically — yesterday's exam cannot protect
   a skill that stopped working, and a re-exam never resets its history.
6. **Leaderboard + JSON export** — skills rank by 60% exam score + 40%
   live reputation; exam reports and the leaderboard export to JSON for
   subnet weight posting.

## Architecture

![SkillForge architecture](docs/architecture.svg)

```mermaid
flowchart LR
    Miner["Miner publishes skill<br/>(code hash + price)"] --> Exam["Validators: hidden exam<br/>secret seed, fresh tasks"]
    Exam -->|pass| License["License bound to<br/>examined code hash"]
    Exam -->|fail / cheat| Reject["Rejected —<br/>no robot can rent it"]
    License --> Rent["Robot rents per execution"]
    Rent --> Split["Royalty split<br/>creator 70% · validator 20% · subnet 10%"]
    Rent --> Rep["Live reputation<br/>(independent rentals only)"]
    Rep -->|collapse| Revoke["License revoked"]
    Identity["Keccak-256 WOTS identity<br/>quantum-ready, one-time keys"] -.-> Miner
    Sandbox["Subprocess sandbox<br/>anti-cheat isolation"] -.-> Exam
    Ghost["GhostHands<br/>human demonstration data"] --> Bridge["konnex-bridge<br/>PoPW adapter"]
    Passport["RoboPassport<br/>robot identity + reputation"] --> Bridge
    License --> Bridge
```

This is Konnex's core vision with a gate in front of it: robots licensing
intelligence on demand and paying for verified physical work — but only
after the intelligence has proven itself on tasks it never saw. The
existing Konnex subnets (drone navigation, roboarm, SLAM) prove miners can
compete on one workload. SkillForge is the exam and licensing layer where
the winning intelligence itself becomes a trustworthy product — one subnet
that makes every other subnet's best policies safely rentable by every
robot.

## Alignment with the Konnex roadmap

Konnex core already plans the market rails: a model/policy registry with
owners, versions, stake, reputation and royalty routing; a publish →
compete → gate → deploy → settle lifecycle; Phase 1 mainnet stablecoin
escrow, payout routers and hardened registries; Phase 2 robot-to-robot
contracts with stablecoin deposits. SkillForge does not duplicate those
rails. It supplies the piece that makes them safe to open — the licensing
gate:

- **Unmemorisable hidden exams** (secret seed, fresh tasks every re-exam)
  in front of the registry, so listing a skill is not the same as being
  trusted to rent it.
- **Cheat evidence a skill cannot erase through its observation**, and a
  license bound to the
  hash of the examined code: swap the code, lose the license until a
  fresh exam.
- **Reputation that can revoke**, moving only on independent rentals and
  never resetting on re-exam — the live half of the gate after the exam
  half.
- Sequenced with the roadmap: testnet subnet-weight integration as milestone 1 (not yet connected today), rental
  escrow and royalty split riding Phase 1 stablecoin settlement rails,
  machine-to-machine skill rental as a Phase 2 robot-to-robot contract
  pattern, sandboxed execution + TEE attestation per PoPW design.

## How this differs — SkillForge vs GhostHands vs Konnex core

This repository holds two separate, complementary Konnex subnet
prototypes. They share a validator pattern because Konnex subnets do,
but they are not duplicates of each other, and neither replaces Konnex
core rails:

| | SkillForge (this subnet) | GhostHands (`ghosthands/`) |
|---|---|---|
| Commodity | A robot **skill** (policy code), rented per execution | Human **demonstration data**, licensed as a dataset |
| Seller | Skill developer / miner | Human teacher with a phone |
| Buyer | A robot (or fleet) that needs the skill now | A robot/model company that needs training data |
| Validators judge | Skill **capability** on hidden exam tasks it never saw | Demonstration **quality and originality** (smoothness, efficiency, safety, anti-plagiarism) |
| Risk prevented | A cheating, memorised, or unsafe skill being rented | Bot, plagiarised, or sloppy data poisoning training |
| Key terms | exam · license · rent per execution | demonstration · grading · dataset license |

Against Konnex core: Konnex plans the registry, royalty routing and
stablecoin settlement rails. SkillForge is not another registry or
market — it is the hidden-exam licensing gate in front of those rails,
so a listed skill is not automatically a rentable skill.

## Run it

Python 3.10+, standard library only. No installs, no keys, no network.

```bash
python3 demo.py                      # full story, deterministic
python3 demo_strengthened.py         # Keccak-256 WOTS identity + sandbox
python3 -m unittest discover -s tests -v   # SkillForge + quantum + sandbox
python3 konnex-bridge/testnet_probe.py     # read-only Konnex testnet proof
```

Demo result (20 hidden delivery tasks + 20 hidden inspection tasks, then
20 paid executions):

| Skill | Delivery | Inspection | Verdict |
|---|---|---|---|
| GreedySorter (naive baseline) | 52.5/100, 10/20 | 41.7/100, 7/20 | rejected — too unreliable to rent |
| **PathfinderPro (sensor memory + replanning)** | **97.7/100, 20/20** | **97.0/100, 20/20** | **licensed for both workloads** |
| OmniscientBot (tries to read the hidden map) | 10.0/100, 0/20 | 10.0/100, 0/20 | rejected — 40 cheat attempts caught |

The licensed skill then earns $24.00 over 20 executions: $16.80 to its
creator, $4.80 to the validator, $2.40 to the subnet, and tops the
leaderboard (combined 89.2). Rentals of the two rejected skills are
refused by the market itself.

## Hardened against hostile skills

The test suite includes attack tests for a malicious or broken skill
(`tests/test_hardening.py`). Each of these worked against an earlier
prototype and now fails safely:

- **Infinite loop / sleeping skill** — every episode has a step limit and
  a wall-clock budget; the timeout cannot be swallowed by
  `except Exception`, and a hanging or crashing policy factory fails its
  own exam, never the validator. A skill raising `SystemExit` or
  `KeyboardInterrupt` to kill the validator just fails its episode.
- **Cheat-evidence erasure** — observations are immutable and hold no
  reference to the access log, so a skill cannot rewrite its position or
  clear the record of its peeking attempts through the observation.
- **Illegal / hostile return values** — non-string actions (including
  objects with a hostile `__eq__`) are counted illegal without ever being
  compared or hashed; hostile observation keys are rejected unhashed.
- **Code swap after licensing** — every rental re-hashes the policy
  (source, bytecode, constants, class attributes), so swapping the
  factory, monkeypatching a method, or tweaking a class attribute all
  suspend the license until a fresh exam.
- **Reputation gaming** — self-rentals, creator-validated rentals and
  renter-validated rentals pay royalties but never move reputation;
  identities compare case-insensitively so `MINER-BIMA` cannot disguise
  a self-rental; repeated successes from one renter count less each
  time; failures always count at full weight. A collapsed reputation
  cannot be whitewashed by swapping code, publishing a new version, or
  republishing after a revoke — history follows the skill name.
- **Price/royalty abuse** — prices must be integer cents within a sane
  cap (no bool/float/astronomical prices), renters can pin the price they
  saw, and royalty rounding (exact integer arithmetic, ties favour the
  creator) always sums exactly to the price. A settled `execution_id`
  can never be charged or counted twice, and the ledger/balances are
  only exposed as copies.
- **Registry abuse** — only the creator can revoke or version a skill;
  duplicate names are caught across case/whitespace variants, revoked
  names cannot be squatted by another creator, and invisible-character
  lookalike identities (`Sorter` + zero-width joiner) are rejected.
- **Exam memorisation** — the exam round lives on the skill, so each
  re-exam derives fresh hidden tasks even through a brand-new validator;
  a factory returning the same policy instance every episode
  (cross-episode memory) fails; no license is issued on fewer than 10
  episodes; cheating in one workload strips licenses in all of them.
- **Invalid parameters** — NaN/inf/absurd time budgets, non-integer
  seeds/episodes/rounds (which used to collide in task derivation),
  bool/float price pins, negative leaderboard limits and NaN
  reputation/score state are all rejected or quarantined instead of
  silently corrupting results.

## How the pieces map to Konnex PoPW

| PoPW element | SkillForge equivalent |
|---|---|
| Signed task instruction, hashed | Exam/rental task generated by validator, skill code hash recorded at publish and re-verified at every rental |
| Policy execution trace | Step-by-step actions the skill returns from observations only |
| Sensor bundle | Limited observation stream (position, goal, sensor radius) |
| Independent validator scoring | Hidden-seed exam per workload: success / efficiency / safety / consistency |
| Stablecoin settlement for verified work | Per-execution rental with automatic 70/20/10 royalty split |

## Roadmap, mapped to Konnex phases

1. **Testnet (now)** — miner/validator join via Konnex SDK; publish
   skills as miner policies, validators post hidden-exam scores (JSON
   export already shaped for this) as subnet weights; skill code hash
   anchored on-chain.
2. **Mainnet Phase 1 (stablecoin settlement)** — rental escrow and
   70/20/10 royalty split riding Konnex's stablecoin escrow/payout rails
   and hardened registries; reputation and license state on-chain.
3. **Phase 2 (robot-to-robot)** — machine-to-machine skill rental as a
   robot-to-robot contract pattern with stablecoin deposits; sandboxed
   skill execution + TEE attestation; richer workloads (3D warehouse,
   then roboarm/drone skill classes) reusing the same exam machinery.
4. **Skill composition** — robots rent a bundle (navigate + grasp +
   inspect) with royalties split across creators.

## Honest limits

- Prototype: the warehouse is a deterministic 2D grid simulation, not a
  physical robot or a physics engine.
- Not yet connected to the Konnex testnet; payments are a local ledger in
  cents, not on-chain settlement.
- Exam tasks are generated, not recorded from real robots; sensor bundles
  are simulated.
- Identities (creator/renter/validator) are plain, case-insensitive
  strings with no authentication yet; production binds them to signed
  subnet identities, which is also what makes sybil-renter resistance
  real. Anyone who can call the market API can assert an execution
  outcome; `execution_id` replay protection only helps when callers
  supply real receipt ids.
- Anti-cheat is observation isolation + attempt logging + episode
  budgets in-process, **plus a subprocess sandbox**
  (`skillforge/sandbox.py`): the seed/task/map never enter the child
  process, resource limits apply, and the parent kills the process
  group at the deadline, so interpreter inspection, cheat-log erasure
  and timeout swallowing are closed. It is process isolation, not a
  VM/TEE — network namespace/seccomp/TEE attestation remain production
  work per Konnex PoPW. The validator seed must be high-entropy in
  production (the demo seed is public and date-like).
- Identity is quantum-ready hash-based, not elliptic-curve:
  `quantum_identity/` implements Keccak-256 WOTS one-time signatures
  (no Ed25519/secp256k1, so Shor does not apply; ~128-bit post-quantum
  at 256-bit hash), with enforced one-time use, verify-and-consume
  anti-replay registry and automatic leaf rotation. RoboPassport's
  HMAC path is prototype-only and must be retired, not run in parallel,
  at testnet integration. See [THREAT_MODEL.md](THREAT_MODEL.md).
- Konnex testnet: read-only probe verified live
  (`konnex-bridge/testnet_probe.py` — chain, finalized head, weights
  commitment). Posting weights still needs validator hotkey/stake/
  subnet registration; that is grant milestone 1, not claimed done.
- Solo-built prototype; no third-party audit yet.

## Also in this repository

This repository holds two Konnex subnet prototypes:

- **SkillForge** (this README) — *Problem:* robot skills do not
  travel; every robot is reprogrammed from scratch, and a buyer
  cannot trust an untested skill. *Why built:* a hidden-exam
  licensing gate so only validator-proven skills can be rented, with
  royalties to their creators.
- **[GhostHands](ghosthands/)** — *Problem:* robots lack enough
  high-quality human demonstration data; what exists is locked inside
  large companies, teachers are never paid per use, and ungraded
  bot/plagiarised data poisons training. *Why built:* a verified
  demonstration-data subnet where anyone teaches robots from their
  phone, validators grade the demonstrations, and quality datasets
  are licensed with royalties back to the teachers. See
  [ghosthands/README.md](ghosthands/README.md).

## License

Apache-2.0. See [LICENSE](LICENSE).

## Connected, adaptable, migratable

SkillForge, GhostHands and RoboPassport share one adapter layer,
[`konnex-bridge/`](konnex-bridge/): a RoboPassport identity anchor binds
renters/teachers/buyers, every prototype emits PoPW-shaped bundles
(task hash, policy trace, sensor bundle, validator score), validator
scores normalise into subnet weights, and settlement already uses the
Phase 1 stablecoin-escrow shape on a local fallback rail. Migration to
Konnex testnet/mainnet is a rail swap, not a rewrite. Integration proof:
`python3 -m unittest discover -s konnex-bridge/tests -v`.
