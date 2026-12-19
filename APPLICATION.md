# Konnex Subnet Builder Grant — application draft (SkillForge)

Ready to paste into the form at subnets.testnet.konnex.world/builders.
Identity used: wadezigh96 / wkamz. No real name anywhere.

## Project name

SkillForge

## One-line pitch (121/140 characters)

The App Store for robot skills: publish a skill, pass hidden validator exams, earn royalties every time a robot rents it.

## Category

**Propose your own subnet.**

Why not "Robot fleet orchestration": SkillForge does not coordinate a
fleet. It is a new workload class — a licensing market where the commodity
being mined, validated and paid for is robot intelligence itself. Miners
compete to publish the best skills, validators compete to examine them
honestly, and any robot rents the winners per execution. That is a subnet
of its own, and it amplifies every existing Konnex subnet: their best
policies become rentable products instead of one-off competition entries.

## Stage

Prototype — working code, deterministic demo, 77 automated tests including
31 attack tests. Not slideware: `python3 demo.py` runs the whole loop
(publish → hidden exams in two workload classes → license → 20 paid
executions → royalty split → leaderboard).

## What is built today

- Skill registry: publish, version, revoke (creator-only); price per
  execution; policy code hash recorded and re-verified at every rental,
  so rented code = examined code — swapping code suspends the license
  until a fresh exam.
- Validator exam in two workload classes — delivery (pickup → dropoff)
  and shelf inspection (visit every checkpoint): 20 hidden tasks each
  from a secret seed, fresh task set on every re-exam so the exam cannot
  be memorised. The skill only receives immutable robot-like observations
  (position, goal, sensor radius); reading hidden state is detected,
  cannot be erased by the skill, and fails the exam. Episodes have step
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
  cheat-evidence erasure, hostile return values, code swap after
  licensing, reputation wash-trading, price/royalty abuse, stranger
  revoke/version, exam memorisation.

## Demo link

https://github.com/wadezigh96/ForgeRobo

## Team

Solo builder (wadezigh96). Background in agent identity, spending-guard
and policy-enforcement systems shipped across multiple chains (agent
passports with limits/approval/kill-switch, MCP-ready guarded wallets),
now applied to robot skill licensing. Committed to shipping SkillForge on
Konnex: the exam/royalty design follows PoPW directly (signed task, policy
trace, sensor bundle, independent validator scoring, paid verified work).

## Grant ask

Spark tier — $25,000, milestone-based:

1. **Testnet integration** — miner/validator join via Konnex SDK; exam
   scores posted as subnet weights; skill code hash anchored on-chain.
2. **On-chain rental settlement** — escrow + automatic 70/20/10 royalty
   split in testKNX; reputation and license state on-chain.
3. **Richer workloads + sandbox** — extend beyond the grid (delivery and
   shelf inspection already run today) to a manipulation skill class
   with simulated sensor bundles, plus sandboxed skill execution.

Grant amounts on the program page are indicative, with final terms set at
acceptance — understood.

## Honest limits (say them before they ask)

- Warehouse is a deterministic 2D grid simulation, not physical robots.
- Not yet connected to Konnex testnet; payments are a local ledger.
- Anti-cheat is observation isolation + attempt logging + episode
  step/time budgets, in-process; production needs sandboxed execution
  and TEE attestation per PoPW design. Identities are plain strings
  until bound to signed subnet identities.
- Solo team; no third-party audit yet.

## Tech call note (for the builder, not the form)

The process includes a tech call after review. Options, in order:
1. Ask politely for written/async format (chat or shared doc) — many
   grant teams accept this; no guarantee.
2. If a call is required, ask for voice-only and prepare written answers
   to likely questions (exam anti-cheat, why a market subnet, testnet
   plan) so the call is mostly reading prepared material.
3. Walking away is always an option; nothing is owed before acceptance.
