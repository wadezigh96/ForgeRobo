"""RoboPassport — Robot Identity and Memory subnet prototype.

Prototype cryptography note: episode authentication uses HMAC-SHA256 with a
shared secret so the whole demo runs on the Python standard library alone.
Production deployment must replace this with asymmetric robot keys
(Ed25519) and, where available, TEE / secure-element attestation. Nothing
here should be treated as production cryptography.
"""

from .identity import IdentityRegistry, RobotIdentity
from .memory import (Checkpoint, Episode, MemoryChain, canonical_json,
                     checkpoint_hash, episode_hash)
from .policy import SpendingPolicy
from .proof import (ProofResult, export_proof, load_proof_file,
                    verify_proof, verify_proof_file, write_proof_file)
from .validator import ValidationResult, Validator
from .simulation import WarehouseRobot

__all__ = [
    "IdentityRegistry",
    "RobotIdentity",
    "Checkpoint",
    "Episode",
    "MemoryChain",
    "canonical_json",
    "checkpoint_hash",
    "episode_hash",
    "SpendingPolicy",
    "ProofResult",
    "export_proof",
    "load_proof_file",
    "verify_proof",
    "verify_proof_file",
    "write_proof_file",
    "ValidationResult",
    "Validator",
    "WarehouseRobot",
]

__version__ = "0.2.0"
