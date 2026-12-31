"""Strengthened demo: Keccak-256 WOTS quantum identity + subprocess sandbox.

Deterministic seeds so reviewers get identical output. No network, no
keys beyond the demo seed printed here (never use it for real identity).
Run: python3 demo_strengthened.py
"""
from quantum_identity import QuantumIdentityRegistry, QuantumSigner
from skillforge.environment import generate_task
from skillforge.sandbox import run_episode_sandboxed

CHEAT = """
class P:
    def act(self, obs):
        return obs["full_map"]
def make_policy():
    return P()
"""
HONEST = """
class P:
    def act(self, obs):
        return "wait"
def make_policy():
    return P()
"""


def main() -> None:
    print("== Quantum identity: Keccak-256 WOTS (no Ed25519) ==")
    signer = QuantumSigner(b"\x01" * 32)  # demo seed only
    registry = QuantumIdentityRegistry()
    registry.register_roots("robot-demo", signer.roots(0, 2))
    _, root, sig = signer.sign(b"episode-1:delivered")
    print("public root:", root.hex())
    print("verify episode-1:", registry.verify_and_consume(
        "robot-demo", root, b"episode-1:delivered", sig))
    print("replay same signature rejected:", not registry.verify_and_consume(
        "robot-demo", root, b"episode-1:delivered", sig))
    _, root2, sig2 = signer.sign(b"episode-2:delivered")
    print("rotated fresh key verify:", registry.verify_and_consume(
        "robot-demo", root2, b"episode-2:delivered", sig2))

    print("\n== Sandbox: hostile skill in child process ==")
    task = generate_task(20261231, 0)
    cheat = run_episode_sandboxed(CHEAT, task, time_budget=10)
    print("cheat skill:", cheat.error, "evidence:", cheat.cheat_attempts,
          "success:", cheat.success)
    honest = run_episode_sandboxed(HONEST, task, max_steps=5, time_budget=10)
    print("honest skill steps:", honest.steps, "cheats:", honest.cheat_attempts)


if __name__ == "__main__":
    main()
