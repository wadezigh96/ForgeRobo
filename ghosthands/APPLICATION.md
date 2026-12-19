# Konnex Subnet Builder Grant — application draft (GhostHands)

Ready to paste into the form at subnets.testnet.konnex.world/builders.
Identity used: wadezigh96 / wkamz. No real name anywhere.

## Project name

GhostHands

## One-line pitch (118/140 characters)

Teach robots from your phone: validators grade your demonstrations, datasets get licensed, you earn royalties per use.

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

Konnex already collects human feedback at scale and plans model/policy
registries, royalty routing, and stablecoin escrow. GhostHands does
not rebuild any of that. It adds the missing quality gate for human
data — grading, anti-bot/anti-plagiarism, and quality-proportional
teacher royalties — so the feedback Konnex collects becomes a licensed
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
