# Konnex Subnet Builder Grant — application draft (GhostHands)

Ready to paste into the form at subnets.testnet.konnex.world/builders.
Identity used: wadezigh96 / wkamz. No real name anywhere.

## Project name

GhostHands

## One-line pitch (118/140 characters)

Teach robots from your phone: validators grade your demonstrations, datasets get licensed, you earn royalties per use.

Prototype today: demonstrations are recorded action sequences in simulation; the phone teleoperation client is milestone 3.

## The problem

Robots learn from examples, and good human demonstration data is the
bottleneck. There is not enough of it: capable hardware is common,
large high-quality demonstration datasets are not. What exists is
locked inside a few large companies, unavailable to independent robot
and model builders. The humans who produced it were paid once, if at
all, even though one demonstration can train a fleet for years — so
skilled people have no reason to teach. And ungraded data is dangerous
to buy: bot-generated, plagiarised, or sloppy demonstrations teach
robots bad habits, with no way for a buyer to tell good data from
filler before paying.

## Why we built this

GhostHands is a verified demonstration-data subnet. Anyone with a
phone can demonstrate a task; independent validators grade every
demonstration (success, smoothness, efficiency, safety, originality)
before it can earn anything; only proven-quality data enters a
licensed dataset; and royalties flow back to the teacher per use.
That attacks all three sides of the problem: supply (millions of
potential teachers instead of a few in-house operators), trust
(anti-bot and anti-plagiarism grading before data is sold), and
incentives (teachers paid per use, not once). It is designed for the
Konnex ecosystem and its registry, royalty and
stablecoin-settlement rails — GhostHands adds the quality gate that
turns human teaching into a licensed asset. Honest scope today: a deterministic simulation
prototype, no phone client or physical robot yet.

## Category

**Propose your own subnet.**

Why: GhostHands is a new workload class — verified human demonstration
data. Miners are human teachers competing on demonstration quality;
validators compete on grading honestly (success, smoothness,
efficiency, safety, originality); the commodity mined and paid for is
training data robots actually learn from. It sequences with the Konnex
roadmap: subnet weights on testnet, stablecoin license settlement in
Phase 1, robot-commissioned demonstration contracts in Phase 2.

## Stage

Prototype — working code, deterministic demo, 80 automated tests
including attack tests. Not slideware: `python3 demo.py` runs the
whole loop (4 teachers graded → licensed dataset → 3 licenses →
quality-proportional royalties).

Open source: Apache-2.0 (see LICENSE); the prototype, demo and tests are public in the linked repository.

## What is built today

- Two deterministic task classes (delivery, shelf inspection) with
  BFS-optimal baselines; demonstrations are action sequences a phone
  teleoperation client would record.
- Independent validator scoring 0–100 (success 40, smoothness 20,
  efficiency 20, safety 10, originality 10), dataset threshold 60.
  Teleport/peek/illegal actions reject outright; plagiarism detection
  catches exact and time-shifted copies, and detour-padded copies are
  rejected as duplicates. Only canonical registered tasks enter the
  dataset (spoofed easy layouts reusing a real task ID are rejected),
  and each teacher keeps one best entry per task, so replays cannot
  farm royalty weight or reputation.
- Four teachers proving discrimination: expert 94.5 accepted,
  beginner 74.0 accepted, cheating bot 10.0 rejected, plagiarist 30.0
  rejected with named reasons.
- Licensed, hashed, versioned dataset; royalty split teachers 70%
  (quality-proportional) / validators 20% / subnet 10% in exact
  integer cents; $1 minimum license, duplicate-license replay
  rejected, self-licensing under the same identity forbidden; teacher
  reputation rises with accepted demos and price-scaled licenses, and
  collapses (ban + entry quarantine) when cheating is caught.

## Why this complements Konnex core

Konnex plans model/policy
registries, royalty routing, and stablecoin escrow. GhostHands does
not rebuild any of that. It adds the missing quality gate for human
data — grading, anti-bot/anti-plagiarism, and quality-proportional
teacher royalties — so human teaching becomes a licensed
asset with provable quality, settled on Konnex rails.

## Demo link

https://github.com/wadezigh96/ForgeRobo/tree/main/ghosthands
Demo: `python3 demo.py`; tests: `python3 -m unittest discover -s tests`
(run from the `ghosthands/` directory).

## Team

Solo builder (wadezigh96). Background in agent identity,
spending-guard and policy-enforcement systems shipped across multiple
chains, now applied to verified human demonstration data. Committed to
shipping GhostHands on Konnex: the design follows PoPW directly
(canonical task instruction — signed in production — movement trace,
sensor bundle, independent validator scoring, paid verified work).

## How this differs — GhostHands vs SkillForge vs Konnex core

This repository holds two separate, complementary Konnex subnet
prototypes. They share a validator pattern because Konnex subnets do,
but they are not duplicates of each other, and neither replaces Konnex
core rails:

| | GhostHands (this subnet) | SkillForge (repository root) |
|---|---|---|
| Commodity | Human **demonstration data**, licensed as a dataset | A robot **skill** (policy code), rented per execution |
| Seller | Human teacher with a phone | Skill developer / miner |
| Buyer | A robot/model company that needs training data | A robot (or fleet) that needs the skill now |
| Validators judge | Demonstration **quality and originality** (smoothness, efficiency, safety, anti-plagiarism) | Skill **capability** on hidden exam tasks it never saw |
| Risk prevented | Bot, plagiarised, or sloppy data poisoning training | A cheating, memorised, or unsafe skill being rented |
| Key terms | demonstration · grading · dataset license | exam · license · rent per execution |

Against Konnex core: Konnex plans the registry, royalty routing and
stablecoin settlement rails. GhostHands is not another registry or
model market — it is the quality gate for human teaching data in front
of those rails, so raw demonstrations are not automatically sellable
training data.

## Grant ask

Spark tier — $25,000, milestone-based:

1. **Testnet integration** — miner/validator join via Konnex SDK;
   demonstration scores posted as subnet weights; dataset hash
   anchored on-chain.
2. **Phase 1 alignment** — stablecoin dataset-license settlement and
   70/20/10 royalty split on Konnex escrow rails; signed teacher
   identities and reputation registry.
3. **Phone client + richer tasks** — mobile teleoperation client,
   manipulation task class with simulated sensor bundles, behavioural
   bot detection.

Grant amounts on the program page are indicative, with final terms set
at acceptance — understood.

## Honest limits (say them before they ask)

- Tasks are deterministic 2D grid simulations, not physical robots.
- No phone client yet; not yet connected to Konnex testnet; payments
  are a local ledger.
- Anti-bot is action-legality + plagiarism detection; production
  needs signed device attestation. Identities are canonicalised but
  not yet authenticated, so fresh-ID sybils are a known residual until
  signed identities land; the validator pool is accounted, not yet
  paid to named validators.
- Solo team; no third-party audit yet.

## Tech call note (for the builder, not the form)

The process includes a tech call after review. Options, in order:
1. Ask politely for written/async format (chat or shared doc) — many
   grant teams accept this; no guarantee.
2. If a call is required, ask for voice-only and prepare written
   answers to likely questions (data quality gate, anti-bot, testnet
   plan) so the call is mostly reading prepared material.
3. Walking away is always an option; nothing is owed before acceptance.

Connected/migratable: GhostHands ships with the shared `konnex-bridge/` adapter (RoboPassport identity anchor, PoPW bundle, subnet weights, Phase 1 escrow shape on local fallback) and integration tests proving all three prototypes connect.
