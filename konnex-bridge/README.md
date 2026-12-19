# Konnex bridge — shared adapter for SkillForge, GhostHands, RoboPassport

Experimental, runnable, standard library only. This layer connects the
three ForgeRobo prototypes to each other and to the shapes Konnex
describes, so migration is a rail swap, not a rewrite:

- **Shared identity** — a RoboPassport key fingerprint becomes the
  identity anchor SkillForge renters and GhostHands buyers/teachers use.
- **PoPW bundle** — signed-task hash, policy trace, sensor bundle and
  validator score in one hashed record, whichever subnet produced it.
- **Subnet weights** — validator scores normalised for weight posting.
- **Phase 1 escrow** — exact-cent stablecoin split shape, running on a
  local fallback ledger until Konnex settlement rails are available.
- **Phase 2 contract** — robot-to-robot contract shape with deposit and
  deadline.

Run the integration proof from the repository root:

```bash
python3 -m unittest discover -s konnex-bridge/tests -v
```

Honest limits: no Konnex testnet connection yet, no real signatures
(RoboPassport prototype HMAC), settlement is a local fallback. The
point is that every prototype already emits Konnex-shaped records.
