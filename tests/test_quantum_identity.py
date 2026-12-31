"""Quantum identity (Keccak-256 WOTS) + sandbox tests. Stdlib only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quantum_identity import (
    QuantumIdentityRegistry, QuantumSigner, WotsKey, keccak256,
    signature_from_hex, signature_to_hex, wots_verify,
)
from skillforge.environment import generate_task
from skillforge.sandbox import run_episode_sandboxed


class TestKeccak(unittest.TestCase):
    def test_published_vectors(self):
        self.assertEqual(
            keccak256(b"").hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual(
            keccak256(b"abc").hex(),
            "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        self.assertEqual(
            keccak256(b"The quick brown fox jumps over the lazy dog").hex(),
            "4d741b6f1eb29cb2a9b9911c82f56fa8d73b04959d3d9d222895df6c0b28aa15")

    def test_not_nist_sha3(self):
        import hashlib
        self.assertNotEqual(keccak256(b"abc"), hashlib.sha3_256(b"abc").digest())

    def test_long_input_multiblock(self):
        self.assertEqual(len(keccak256(b"x" * 500)), 32)
        self.assertNotEqual(keccak256(b"x" * 500), keccak256(b"x" * 501))


class TestWots(unittest.TestCase):
    def test_sign_verify_roundtrip(self):
        key = WotsKey(b"\x03" * 32)
        sig = key.sign(b"episode-42")
        self.assertTrue(wots_verify(key.public_root, b"episode-42", sig))
        self.assertFalse(wots_verify(key.public_root, b"episode-43", sig))

    def test_one_time_enforced(self):
        key = WotsKey(b"\x04" * 32)
        key.sign(b"first")
        with self.assertRaises(RuntimeError):
            key.sign(b"second")
        with self.assertRaises(RuntimeError):
            key.sign(b"first")  # even the same message

    def test_forgery_from_revealed_signature_fails(self):
        # Attacker sees one signature, tries to sign a different message
        # by reusing/advancing revealed chain values.
        key = WotsKey(b"\x05" * 32)
        sig = key.sign(b"pay 1")
        self.assertFalse(wots_verify(key.public_root, b"pay 1000000", sig))

    def test_signature_hex_roundtrip(self):
        key = WotsKey(b"\x06" * 32)
        sig = key.sign(b"m")
        self.assertEqual(signature_from_hex(signature_to_hex(sig)), sig)

    def test_bad_inputs_rejected(self):
        self.assertFalse(wots_verify(b"short", b"m", []))
        self.assertFalse(wots_verify(b"\x00" * 32, b"m", [b"\x00" * 32] * 67))
        with self.assertRaises(ValueError):
            WotsKey(b"short")


class TestRegistry(unittest.TestCase):
    def test_consume_once_replay_rejected(self):
        signer = QuantumSigner(b"\x07" * 32)
        reg = QuantumIdentityRegistry()
        reg.register_roots("robot-1", signer.roots(0, 2))
        _, root, sig = signer.sign(b"ep1")
        self.assertTrue(reg.verify_and_consume("robot-1", root, b"ep1", sig))
        self.assertFalse(reg.verify_and_consume("robot-1", root, b"ep1", sig))
        self.assertFalse(reg.verify_and_consume("robot-1", root, b"other", sig))

    def test_failed_attempt_does_not_burn_root(self):
        signer = QuantumSigner(b"\x08" * 32)
        reg = QuantumIdentityRegistry()
        reg.register_roots("robot-1", signer.roots(0, 1))
        _, root, sig = signer.sign(b"ep1")
        self.assertFalse(reg.verify_and_consume("robot-1", root, b"evil", sig))
        self.assertTrue(reg.verify_and_consume("robot-1", root, b"ep1", sig))

    def test_rotation_and_revoke_and_state_persistence(self):
        signer = QuantumSigner(b"\x09" * 32)
        reg = QuantumIdentityRegistry()
        reg.register_roots("robot-1", signer.roots(0, 2))
        _, root, sig = signer.sign(b"ep1")
        self.assertTrue(reg.verify_and_consume("robot-1", root, b"ep1", sig))
        restored = QuantumIdentityRegistry()
        restored.import_state(reg.export_state())
        self.assertFalse(restored.verify_and_consume("robot-1", root, b"ep1", sig))
        restored.revoke("robot-1")
        _, root2, sig2 = signer.sign(b"ep2")
        self.assertFalse(restored.verify_and_consume("robot-1", root2, b"ep2", sig2))

    def test_duplicate_root_registration_rejected(self):
        signer = QuantumSigner(b"\x0a" * 32)
        reg = QuantumIdentityRegistry()
        roots = signer.roots(0, 1)
        reg.register_roots("robot-1", roots)
        with self.assertRaises(ValueError):
            reg.register_roots("robot-1", roots)


GOOD = """
class P:
    def act(self, obs):
        return "wait"
def make_policy():
    return P()
"""
CHEAT = """
class P:
    def act(self, obs):
        return obs["secret_seed"]
def make_policy():
    return P()
"""
LOOP = """
class P:
    def act(self, obs):
        while True:
            pass
def make_policy():
    return P()
"""
INSPECT = """
import sys
class P:
    def act(self, obs):
        # try to reach validator internals: they are not in this process
        frames = []
        f = sys._getframe()
        while f is not None:
            frames.append(f.f_globals.get("__name__", ""))
            f = f.f_back
        return "wait" if "skillforge.environment" not in frames else "up"
def make_policy():
    return P()
"""


class TestSandbox(unittest.TestCase):
    def test_honest_skill_runs(self):
        result = run_episode_sandboxed(GOOD, generate_task(999, 0),
                                       max_steps=5, time_budget=10)
        self.assertEqual(result.steps, 5)
        self.assertEqual(result.cheat_attempts, [])

    def test_cheat_attempt_caught_evidence_in_parent(self):
        result = run_episode_sandboxed(CHEAT, generate_task(999, 0),
                                       time_budget=10)
        self.assertEqual(result.error, "cheat_attempt")
        self.assertIn("secret_seed", result.cheat_attempts)
        self.assertFalse(result.success)

    def test_infinite_loop_killed_at_budget(self):
        result = run_episode_sandboxed(LOOP, generate_task(999, 0),
                                       time_budget=2)
        self.assertTrue(result.timed_out)
        self.assertFalse(result.success)

    def test_validator_internals_not_in_child(self):
        result = run_episode_sandboxed(INSPECT, generate_task(999, 0),
                                       max_steps=3, time_budget=10)
        self.assertEqual(result.steps, 3)  # waited: no validator frames found


if __name__ == "__main__":
    unittest.main()


class TestSignerPersistence(unittest.TestCase):
    def test_restart_never_reuses_leaf(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "leaf.state")
            s1 = QuantumSigner(b"\x0b" * 32, state_path=state)
            i1, root1, _ = s1.sign(b"ep1")
            s2 = QuantumSigner(b"\x0b" * 32, state_path=state)  # restart
            i2, root2, _ = s2.sign(b"ep2")
            self.assertEqual((i1, i2), (0, 1))
            self.assertNotEqual(root1, root2)
