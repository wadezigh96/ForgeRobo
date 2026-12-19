# Konnex Subnet Builder Grant — application draft (SkillForge)

Ready to paste into the form at subnets.testnet.konnex.world/builders.
Identity used: wadezigh96 / wkamz. No real name anywhere.

## Project name

SkillForge

## One-line pitch (119/140 characters)

The hidden-exam licensing gate for Konnex robot skills: no skill rents until validators prove it on tasks it never saw.

## Category

**Propose your own subnet.**

Why not "Robot fleet orchestration": SkillForge does not coordinate a
fleet. It is a new workload class — the exam and licensing layer for
robot intelligence itself. Miners compete to publish the best skills,
validators compete to examine them honestly under hidden tasks, and only
skills that pass become rentable per execution. That is a subnet of its
own, and it amplifies every existing Konnex subnet: their best policies
gain a trustworthy path to becoming rentable products instead of one-off
competition entries. It is also sequenced with the Konnex roadmap:
testnet subnet-weight integration as milestone 1 (not yet connected today), Phase 1 mainnet stablecoin escrow and
hardened registries for settlement, Phase 2 robot-to-robot contracts for
machine-to-machine skill rental.

## Why this complements Konnex core

Konnex's own design already plans the market rails: a model/policy
registry with owners, versions, stake, reputation and royalty routing,
a publish → compete → gate → deploy → settle lifecycle, stablecoin
escrow and payout routers on mainnet, and robot-to-robot contracts
after that. SkillForge does not duplicate those rails — it supplies the
piece that makes them safe to open: a licensing gate in front of the
market.

- **Unmemorisable hidden exams.** Skills are examined on tasks generated
  from a secret seed, with a fresh task set on every re-exam. A skill
  cannot train on the exam, because it never sees it.
- **Cheat evidence that cannot be erased through the observation.**
  Observations are immutable and hold no reference to the access log; a
  skill that tries to read hidden state through its observation is
  caught, and cannot delete the record of trying.
- **License bound to examined code.** The license is tied to the hash of
  the exact policy code that passed. Swap the code and the license
  suspends itself until a fresh exam — rented code is examined code.
- **Reputation that can revoke.** Live execution reputation moves only
  on independent rentals, never resets on re-exam, and a collapse
  auto-revokes the license. Yesterday's exam cannot protect a skill
  that stopped working.

In PoPW terms, SkillForge is the validator "gate" step made rigorous:
signed task, policy trace from observations only, simulated sensor
bundle, independent scoring on safety / task match / efficiency — run
before a skill is allowed to earn, not only after it acts. Konnex core
provides registry, escrow and settlement; SkillForge provides the
proof that a skill deserved to be rented in the first place.

## Stage

Prototype — working code, deterministic demo, 101 automated tests including
55 attack tests. Not slideware: `python3 demo.py` runs the whole loop
(publish → hidden exams in two workload classes → license → 20 paid
executions → royalty split → leaderboard).

Open source: Apache-2.0 (see LICENSE); the prototype, demo and tests are public in the linked repository.

## What is built today

- Skill registry: publish, version, revoke (creator-only); price per
  execution; policy code hash recorded and re-verified at every rental,
  so rented code = examined code — swapping code suspends the license
  until a fresh exam.
- Validator exam in two workload classes — delivery (pickup → dropoff)
  and shelf inspection (visit every checkpoint): 20 hidden tasks each
  from a secret seed, fresh task set on every re-exam so the exam cannot
  be memorised. The skill only receives immutable robot-like observations
  (position, goal, sensor radius); reading hidden state through the
  observation is detected, cannot be erased through the observation,
  and fails the exam. Episodes have step
  and wall-clock budgets, so a looping or sleeping skill times out
  instead of hanging the validator. Scoring: success 50, efficiency 25,
  safety 15, consistency 10; license threshold 70 with ≥80% success,
  per workload class.
- Three competing skills proving the exam works: naive greedy baseline
  scores 52.5 delivery / 41.7 inspection (rejected), sensor-memory
  pathfinding skill scores 97.7 and 97.0 with 20/20 success in both
  (licensed for both workloads), a cheating skill that tries to read the
  hidden map scores 10.0 in both with 40 cheat attempts caught
  (rejected).
- Rental market: only licensed skills can be rented; royalty splits
  creator 70% / validator 20% / subnet 10% automatically with rounding
  that never creates or destroys a cent; reputation moves only on
  independent executions (self-rentals cannot pump it, repeated
  same-renter successes count less), a reputation collapse auto-revokes
  the license, and a re-exam never resets reputation history.
- Leaderboard (60% exam + 40% live reputation) and JSON export of exam
  reports and the leaderboard, shaped for posting subnet weights.
- Hardening proven by attack tests: infinite-loop/sleeping skills,
  cheat-evidence erasure, hostile return values, code swap and
  monkeypatching after licensing, reputation wash-trading (including
  case-variant self-rentals and reputation whitewashing via new
  versions), price/royalty abuse, stranger revoke/version, exam
  memorisation and replay through a fresh validator, singleton-factory
  cross-episode memory, `SystemExit` process-kill attempts, rental
  replay via settled execution ids, and NaN/invalid-parameter abuse.

## Demo link

https://github.com/wadezigh96/ForgeRobo

## Team

Solo builder (wadezigh96). Background in agent identity, spending-guard
and policy-enforcement systems shipped across multiple chains (agent
passports with limits/approval/kill-switch, MCP-ready guarded wallets),
now applied to robot skill licensing. Committed to shipping SkillForge on
Konnex: the exam/royalty design follows PoPW directly (signed task, policy
trace, sensor bundle, independent validator scoring, paid verified work).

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

## Grant ask

Spark tier — $25,000, milestone-based, mapped to the Konnex roadmap:

1. **Testnet integration (current testnet)** — miner/validator join via
   Konnex SDK; hidden-exam scores posted as subnet weights (JSON export
   already shaped for this); skill code hash anchored on-chain so the
   license binds to examined code from day one.
2. **Mainnet Phase 1 alignment (stablecoin settlement)** — rental
   escrow and automatic 70/20/10 royalty split riding Konnex's
   stablecoin escrow/payout rails and hardened registries, not a
   parallel payment system; reputation and license state on-chain,
   dual-stake aware for validators.
3. **Phase 2 alignment (robot-to-robot) + sandbox** — machine-to-machine
   skill rental as a robot-to-robot contract pattern with stablecoin
   deposits; sandboxed skill execution and TEE attestation per PoPW
   design; a manipulation skill class with simulated sensor bundles
   beyond today's delivery/inspection grid.

Grant amounts on the program page are indicative, with final terms set at
acceptance — understood.

## Honest limits (say them before they ask)

- Warehouse is a deterministic 2D grid simulation, not physical robots.
- Not yet connected to Konnex testnet; payments are a local ledger.
- Anti-cheat is observation isolation + attempt logging + episode
  step/time budgets, in-process; a skill that inspects interpreter
  internals (imports the environment, disables the timeout signal,
  mutates reachable objects) needs sandboxed execution and TEE
  attestation per PoPW design. Identities are plain case-insensitive
  strings until bound to signed subnet identities, and the validator
  seed must be high-entropy in production (the demo seed is public).
- Solo team; no third-party audit yet.

## Tech call note (for the builder, not the form)

The process includes a tech call after review. Options, in order:
1. Ask politely for written/async format (chat or shared doc) — many
   grant teams accept this; no guarantee.
2. If a call is required, ask for voice-only and prepare written answers
   to likely questions (exam anti-cheat, why a market subnet, testnet
   plan) so the call is mostly reading prepared material.
3. Walking away is always an option; nothing is owed before acceptance.

Connected/migratable: SkillForge ships with the shared `konnex-bridge/` adapter (RoboPassport identity anchor, PoPW bundle, subnet weights, Phase 1 escrow shape on local fallback) and integration tests proving all three prototypes connect.
