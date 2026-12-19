# GhostHands

**Teach robots from your phone: validators grade your demonstrations,
datasets get licensed, you earn royalties per use.**

Robots do not lack hardware. They lack enough good examples of human
movement. GhostHands is a Konnex subnet where ordinary people teach
robots by teleoperating a simulated arm/drone from their phone,
independent validators grade every demonstration, the good ones enter a
licensed dataset, and robot/model companies pay to license that dataset
— with royalties flowing back to the human teachers per use.

## The problem

Robots learn from examples, and good human demonstration data is the
bottleneck:

- **There is not enough of it.** Capable robot hardware is common;
  large, high-quality datasets of humans performing real tasks are
  not. Training stalls waiting for examples.
- **What exists is locked up.** The best demonstration data sits
  inside a few large companies, collected by their own operators.
  Independent robot and model builders cannot buy it at any price,
  and the humans who produced it were paid once, if at all.
- **Teachers are never paid per use.** A demonstration can train a
  fleet for years, yet the person who taught it earns nothing after
  the recording session — so skilled people have no reason to teach.
- **Ungraded data poisons training.** Bot-generated, plagiarised, or
  sloppy demonstrations mixed into a dataset teach robots bad habits,
  and buyers have no way to tell good data from filler before paying.

## Why we built this

GhostHands is a verified demonstration-data subnet: anyone with a
phone can demonstrate a task, independent validators grade the
demonstration before it can earn anything, and only proven-quality
data enters a licensed dataset — with royalties flowing back to the
teacher every time that data is used. That solves the supply problem
(millions of potential teachers instead of a few in-house operators),
the trust problem (grading, anti-bot and anti-plagiarism checks before
data is sold), and the incentive problem (teachers are paid per use,
not once). It is built to live inside the Konnex ecosystem: Konnex is building the registry,
royalty and stablecoin-settlement rails; GhostHands adds the missing
quality gate that turns human teaching into a licensed asset robots can
safely learn from. Today this is a deterministic simulation prototype
— no phone client or physical robot yet (see Honest limits).

![Architecture](docs/architecture.svg)

## How it works

1. **Teach** — a human records a demonstration: a sequence of actions
   for a task (delivery: pick up and deliver an object; inspection:
   visit every checkpoint).
2. **Validate** — an independent validator replays the demonstration
   and scores it 0–100: success 40, smoothness (low jerk) 20,
   efficiency 20, safety (collisions) 10, originality 10.
   Teleport/peek/illegal actions and plagiarism (exact or time-shifted
   copies) are rejected outright, whatever the score; copies padded
   with detour loops around a verbatim core are rejected as duplicates.
   Only canonical registered tasks can enter the dataset — a spoofed
   easy layout reusing a real task ID is rejected.
3. **Dataset** — demonstrations scoring ≥60 enter a hashed, versioned
   dataset, weighted by quality. One best entry per teacher per task:
   replays and variant spam cannot multiply royalty weight.
4. **License** — robot/model companies license the dataset. Royalties
   split teachers 70% (proportional to quality contribution),
   validators 20%, subnet 10%, split in exact integer cents so no cent
   is created or lost. Licenses have a $1 minimum, the same buyer
   cannot re-license the identical dataset, and a teacher cannot
   license their own dataset under the same (canonicalised) identity.
5. **Reputation** — rises with accepted demonstrations and with real
   licenses (scaled by price paid); collapses to zero, with the
   identity banned and its entries quarantined out of the dataset,
   when cheating or plagiarism is caught.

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

## Run it

```bash
python3 demo.py                          # deterministic end-to-end demo
python3 -m unittest discover -s tests    # 80 tests, incl. attack tests
```

Python 3.10+ standard library only. No dependencies, no network.

Demo result: expert teacher **94.5 accepted**, beginner **74.0
accepted**, cheating bot **10.0 rejected**, plagiarist **30.0
rejected**; three dataset licenses ($120 + $120 + $300) pay the expert
$211.99 and the beginner $166.01 in quality-proportional royalties.

## Why this fits Konnex

Konnex policies are trained on human demonstrations and feedback.
GhostHands turns human teaching into a *verified
demonstration-data subnet* that complements — not duplicates — the Konnex
core (model/policy registry, royalty routing, stablecoin escrow):

- **PoPW-shaped**: canonical task instruction (signed in production),
  movement trace, simulated sensor bundle, independent validator
  scoring, paid verified work.
- **Phase 1 mainnet**: dataset licenses settle in stablecoin escrow on
  Konnex rails; dataset hashes and teacher reputation anchor in the
  hardened registries.
- **Phase 2**: robot-to-human data contracts — a fleet that fails a
  task automatically commissions demonstrations for exactly that task,
  with deposits and deadlines.

What GhostHands adds that the core does not have: the *quality gate
for human data* — smoothness/efficiency/safety grading, anti-bot and
anti-plagiarism detection (including time-shifted copies), and
quality-proportional teacher royalties.

## Roadmap

1. **Testnet** — miner/validator join via Konnex SDK; demonstration
   scores posted as subnet weights; dataset hash anchored on-chain.
2. **Phase 1 alignment** — stablecoin license settlement + royalty
   split on Konnex escrow rails; signed teacher identities.
3. **Phase 2 alignment** — phone teleoperation client, richer tasks
   (manipulation with simulated sensor bundles), robot-commissioned
   demonstration contracts.

## Honest limits

- Tasks are deterministic 2D grid simulations, not physical robots.
- No phone client yet; demonstrations are action sequences.
- Not yet connected to Konnex testnet; payments are a local ledger.
- Anti-bot is action-legality + plagiarism detection; production needs
  signed device attestation and behavioural bot detection.
- Identities are canonicalised strings, not yet authenticated: a
  banned teacher or self-dealing buyer can reappear under a fresh ID
  until signed identities land (roadmap step 2). The first submitter
  of an identical optimal route wins; a later identical route is
  flagged as plagiarism, so production needs an appeal path.
- The 20% validator pool is accounted, not yet paid to named
  validators; already-paid royalties are not clawed back if a teacher
  is later caught cheating (their entries are quarantined instead).
- Solo builder; no third-party audit yet.

## License

Apache-2.0.

## Connected, adaptable, migratable

GhostHands shares the [`konnex-bridge/`](../konnex-bridge/) adapter with
SkillForge and RoboPassport: RoboPassport identity anchors, PoPW-shaped
bundles for graded demonstrations, subnet weights from grading scores,
and Phase 1 escrow-shaped dataset settlement on a local fallback rail.
Migration to Konnex is a rail swap, not a rewrite.
