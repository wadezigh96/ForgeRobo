"""Root-level shim so `unittest discover -s robopassport/tests` works from repo root.

The real package is robopassport/robopassport/; extend __path__ to it and
re-export its public API. Running from inside robopassport/ still resolves
the inner package directly.
"""
import os as _os

__path__.append(_os.path.join(_os.path.dirname(__file__), "robopassport"))

from .identity import IdentityRegistry, RobotIdentity  # noqa: E402,F401
from .memory import (Checkpoint, Episode, MemoryChain, canonical_json,  # noqa: E402,F401
                     checkpoint_hash, episode_hash)
from .policy import SpendingPolicy  # noqa: E402,F401
from .proof import (ProofResult, export_proof, load_proof_file,  # noqa: E402,F401
                    verify_proof, verify_proof_file, write_proof_file)
from .validator import ValidationResult, Validator  # noqa: E402,F401
from .simulation import WarehouseRobot  # noqa: E402,F401
