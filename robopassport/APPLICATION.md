# Konnex Subnet Builder application — draft (NOT submitted)

Prepared 20 Dec 2026. Do not submit without the owner's explicit decision.
Identity used outwardly: wadezigh96 / wkamz only.

## Form answers (paste-ready, English)

**Project / team name**
RoboPassport

**Your name**
wkamz

**Role**
Solo builder / tech lead

**Work email**
(use the email the owner chooses at submission time)

**Twitter / X**
(optional — only if the owner wants to share a handle)

**GitHub / portfolio**
https://github.com/wadezigh96/ForgeRobo/tree/main/robopassport

**One-line pitch** (≤140 characters)
Signed robot identity + tamper-evident memory + owner action limits, so validators reward only verifiable robot work.

**Subnet category**
Robot Identity and Memory

**Stage**
Prototype

**Demo link**
https://github.com/wadezigh96/ForgeRobo/tree/main/robopassport — run
`python3 demo.py`; tests: `python3 -m unittest discover -s tests` (94 tests).
Honest delivery + inspection episodes score 100; tamper/replay/cross-robot/
over-limit/revoked/stale-key attacks are rejected; the demo exports a proof
bundle, verifies it offline, and resumes a fresh validator from a signed
checkpoint.

**Team size & key members**
Solo builder. Background in agent identity and spending-guard systems:
agent passports with human-proof binding, multisig pocket-wallet guard
with per-asset limits, allowlists, owner approval and kill switch
(public repos, hackathon submissions). RoboPassport applies the same
identity + limits pattern to robots: signed identity registry with key
rotation/revocation, hash-chained episodic memory, owner policy, and an
independent PoPW-style validator with per-category spend limits, signed
checkpoints, key-rotation semantics, subnet-global duplicate-task
rejection, and offline-verifiable proof bundles.
94 tests (including attack tests), deterministic demo, Apache-2.0.
Committed to shipping RoboPassport on Konnex: milestone 2 packages the
miner/validator against the Konnex SDK and registers the workload schema
on testnet.

**Grant ask (optional section)**
Spark tier ($25,000), milestone-based:
1. Ed25519 robot keys + attestation-ready identity registry (replacing the
   prototype HMAC, which also removes the trusted-channel caveat for offline
   proof verification); persisted validator state; sensor-bundle schema with
   off-chain bundle hashing.
2. Konnex SDK integration: miner/validator packaged for testnet, workload
   schema registered, episodes submitted and scored on testnet.
3. Fleet mode (many robots, one owner policy) on the same identity/memory
   layer (delivery + inspection workloads already run on it in prototype);
   expanded docs and demo for the already-public Apache-2.0 repository.
No prior grant funding for this project.

## Honest notes for the owner (not part of the form)

- Process on the official page: Apply → Review (5–7 business days) →
  **Tech call** → Decision → Onboarding. The page does not say whether
  the tech call requires camera. Before submitting, decide: the call is
  part of the path to any grant.
- Options if a call is scheduled: ask in writing for a text-based or
  voice-only format, prepare written answers to likely design questions
  (identity model, PoPW scoring, SDK integration plan) in advance, or
  decline and withdraw. No guarantee they agree to a non-call format.
- Prototype honesty: simulated robot, HMAC prototype auth (production
  Ed25519/TEE; offline proof verification currently needs the verification
  secret via a trusted channel, bound to the registered fingerprint), not
  yet on Konnex testnet, validator state in-memory with checkpoint resume.
  The draft above says exactly that; do not inflate it at submission time.
- Grant amounts on the page are "indicative — final terms set at
  acceptance", so $25,000 Spark is a tier, not a promise.
Grant amounts on the program page are indicative, with final terms set at acceptance — understood.

