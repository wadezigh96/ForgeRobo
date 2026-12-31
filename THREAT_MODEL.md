# ForgeRobo threat model

Scope: SkillForge (hidden-exam licensing), GhostHands (demonstration
data), RoboPassport (robot identity/memory), konnex-bridge (PoPW
adapter), quantum_identity (Keccak-256 WOTS). Prototype, solo-built,
no third-party audit yet. This document states what is defended,
what is not, and where the evidence lives (tests), so grant reviewers
do not have to take claims on faith.

## Assets
- Validator secret seed + hidden exam tasks (memorisation = free license)
- License/reputation state (whitewashing a collapsed skill)
- Royalty ledger (creating/destroying cents, double-charging)
- Robot identity keys (impersonation, replayed episodes)
- Demonstration dataset integrity (bot/plagiarised data poisoning)

## Attackers
1. Hostile skill code submitted by a miner (arbitrary Python).
2. Dishonest creator/renter gaming reputation and royalties.
3. Impersonator replaying or forging identity signatures — including a
   future quantum attacker (Shor vs elliptic curves).
4. Sybil renters/teachers (many fake identities).

## Defences, with evidence
| Threat | Defence | Evidence |
|---|---|---|
| Exam memorisation | Secret seed, fresh tasks per re-exam round, round lives on skill | tests/test_skillforge.py, test_hardening.py |
| Peeking at map/seed via observation | Immutable observation, forbidden keys logged outside skill reach | test_inspection.py |
| Interpreter inspection / validator mutation / SIGALRM disable | **Subprocess sandbox**: seed/task/map never enter child, rlimits, process-group kill at deadline, cheat evidence held by parent | skillforge/sandbox.py, tests/test_quantum_identity.py::TestSandbox |
| Infinite loop / sleep / SystemExit | Step + wall-clock budgets; sandbox kill cannot be swallowed | test_hardening.py, TestSandbox |
| Code swap after licensing | License bound to code hash, re-hashed every rental | test_hardening.py |
| Reputation whitewash / self-rental | History follows skill name, independent rentals only, diminishing returns per renter | test_hardening.py |
| Royalty rounding / double charge | Exact integer split, execution_id replay protection | test_skillforge.py |
| Identity forgery (classical) | HMAC registry today; **Keccak-256 WOTS** public-root identity, verify-and-consume | quantum_identity/, TestWots/TestRegistry |
| Identity forgery (quantum, Shor) | Hash-based signatures only — no Ed25519/secp256k1 anywhere in identity path; 256-bit Keccak ≈128-bit post-quantum (Grover) | quantum_identity/wots.py |
| WOTS key reuse (catastrophic for one-time schemes) | sign() burns key before signing, second call raises; registry consumes each root exactly once, replay rejected, state export/import | TestWots.test_one_time_enforced, TestRegistry |
| Old classical key still live beside PQ key | RoboPassport HMAC is prototype-only and labelled as such; production identity = WOTS roots pinned in registry, HMAC path must be retired at testnet integration, not run in parallel | robopassport/robopassport/identity.py, this file |
| Double-dip PoPW bundle across subnets | BundleRegistry claim-once | konnex-bridge/tests |
| Bot/plagiarised demonstrations | GhostHands grading: smoothness/efficiency/safety/originality | ghosthands/tests |

## Known gaps (not defended yet — grant milestones)
- Sandbox is process isolation, not VM/TEE: child can read
  world-readable files and attempt network access on a networked host.
  Production: network namespace + seccomp + TEE attestation (PoPW).
- WOTS master-seed compromise compromises future leaves; consumed-root
  state must be persisted (export/import provided) or replays return.
- Pure-Python Keccak is slow; WOTS here is WOTS-family, not a NIST
  parameter set (XMSS/SPHINCS+ migration path).
- No Konnex testnet posting yet: read-only probe proves RPC/chain
  liveness and weights-payload commitment
  (`konnex-bridge/testnet_probe.py`); posting needs validator hotkey,
  stake, subnet registration.
- Sybil resistance needs staked subnet identities; string identities
  in SkillForge market are unauthenticated until bound to WOTS roots.
- 2D grid simulation, generated tasks, local ledger, solo, self-authored
  tests, no independent audit, no concurrency/crash/partition tests.

- CI workflow is in `docs/ci-workflow.yml`: the push credential lacks
  GitHub `workflow` scope, so it cannot be installed at
  `.github/workflows/ci.yml` from here; repo owner can move it in the
  GitHub UI (one step) to activate CI.
