"""Root-level shim so `unittest discover -s ghosthands/tests` works from repo root.

The real package is ghosthands/ghosthands/; extend __path__ to it and
re-export its public API. Running from inside ghosthands/ still resolves
the inner package directly.
"""
import os as _os

__path__.append(_os.path.join(_os.path.dirname(__file__), "ghosthands"))

from .dataset import GhostHands, License  # noqa: E402,F401
from .environment import DELIVERY_TASK, INSPECTION_TASK, TASKS, Task, replay  # noqa: E402,F401
from .validator import Verdict, validate  # noqa: E402,F401
