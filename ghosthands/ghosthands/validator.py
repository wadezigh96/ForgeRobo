"""Independent demonstration-quality validator.

Scores a human demonstration 0-100:
  success 40, smoothness (low jerk) 20, efficiency 20, safety 10,
  originality 10. Critical failures (illegal/teleport actions, peeking
  at hidden state, plagiarism) reject the demonstration outright no
  matter how good the rest looks.

Prototype identity note: teacher/buyer IDs are canonicalised strings
(case/whitespace variants collapse to one identity), but they are NOT
authenticated here. Signed identities are a production requirement;
without them a banned teacher can still reappear under a fresh ID.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from types import MappingProxyType
from typing import Mapping

from .environment import MAX_DEMO_ACTIONS, Task, is_valid_task, replay

DATASET_THRESHOLD = 60.0
PLAGIARISM_SIMILARITY = 0.90
# A copy padded with detour loops can push plain similarity below 0.90
# while still containing >=90% of the original as matching blocks.
PLAGIARISM_CONTAINMENT = 0.90
CHEAT_ACTIONS = frozenset({"teleport", "peek_state", "set_position", "skip"})
MAX_ACTION_LENGTH = 32
MAX_EXISTING = 4096
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def canonical_id(value: object) -> str | None:
    """Canonical identity, or None if not a usable ID.

    Strips/case-folds so ``" Ana "``, ``"ANA"`` and ``"ana"`` are the
    same teacher/buyer (previously a self-licensing bypass), and
    rejects control/zero-width/unicode look-alikes and over-long IDs
    instead of echoing them into logs or reputation keys.
    """
    if not isinstance(value, str):
        return None
    canon = value.strip().casefold()
    return canon if _ID_RE.match(canon) else None


def canonical_action(value: str) -> str:
    """Canonical action token: ``" Teleport "``/``"PEEK-STATE"`` must be
    recognised as the cheat they are, not as unknown-but-harmless."""
    return re.sub(r"[\s-]+", "_", value.strip().casefold())


def canonical_actions(actions: object) -> list[str] | None:
    """Canonical action list, or None if malformed/oversized."""
    if not isinstance(actions, (list, tuple)):
        return None
    if len(actions) > MAX_DEMO_ACTIONS:
        return None
    out: list[str] = []
    for a in actions:
        if not isinstance(a, str) or len(a) > MAX_ACTION_LENGTH:
            return None
        out.append(canonical_action(a))
    return out


def demo_hash(task_id: str, actions: list[str] | tuple[str, ...]) -> str:
    payload = json.dumps([task_id, list(actions)], separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def normalized(actions: list[str] | tuple[str, ...]) -> list[str]:
    """Strip timing padding so time-shifted copies still match.

    Removes waits and collapses immediate back-and-forth padding
    (e.g. left,right,left,right) that a plagiarist might insert.
    """
    seq = [a for a in actions if a != "wait"]
    changed = True
    while changed:
        changed = False
        out: list[str] = []
        i = 0
        while i < len(seq):
            if (
                i + 1 < len(seq)
                and {seq[i], seq[i + 1]} in ({"left", "right"}, {"up", "down"})
            ):
                i += 2
                changed = True
                continue
            out.append(seq[i])
            i += 1
        seq = out
    return seq


def _matcher(a: list[str], b: list[str]) -> SequenceMatcher:
    # autojunk=False: the default heuristic treats frequent moves as
    # junk in long sequences and distorts the similarity score.
    return SequenceMatcher(None, a, b, autojunk=False)


def similarity(a: list[str] | tuple[str, ...], b: list[str] | tuple[str, ...]) -> float:
    na, nb = normalized(a), normalized(b)
    if not na or not nb:
        return 0.0
    return _matcher(na, nb).ratio()


def containment(a: list[str] | tuple[str, ...], b: list[str] | tuple[str, ...]) -> float:
    """Fraction of the shorter normalised demo matched inside the other.

    Catches insertion-padded copies (detour loops around a verbatim
    core) that plain similarity misses.
    """
    na, nb = normalized(a), normalized(b)
    if not na or not nb:
        return 0.0
    matched = sum(block.size for block in _matcher(na, nb).get_matching_blocks())
    return matched / min(len(na), len(nb))


def _similarity_and_containment(
    na: list[str], other_actions: list[str]
) -> tuple[float, float]:
    """Both plagiarism metrics from one matcher pass (bounded work)."""
    nb = normalized(other_actions)
    if not na or not nb:
        return 0.0, 0.0
    matcher = _matcher(na, nb)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matcher.ratio(), matched / min(len(na), len(nb))


@dataclass(frozen=True)
class Verdict:
    teacher_id: str
    task_id: str
    score: float
    accepted: bool
    reasons: tuple[str, ...] = ()
    components: Mapping[str, float] = field(
        default_factory=lambda: MappingProxyType({})
    )
    demo_id: str = ""
    cheat: bool = False


def _sanitize_existing(
    existing: object,
) -> list[tuple[str, str, list[str]]] | None:
    """Validate the plagiarism baseline; None means malformed.

    Failing closed matters: silently ignoring a malformed baseline
    would let a copy through as original.
    """
    if existing is None:
        return []
    if not isinstance(existing, (list, tuple)) or len(existing) > MAX_EXISTING:
        return None
    out: list[tuple[str, str, list[str]]] = []
    for item in existing:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            return None
        other_teacher, other_task, other_actions = item
        canon_teacher = canonical_id(other_teacher)
        canon_actions = canonical_actions(other_actions)
        if canon_teacher is None or not isinstance(other_task, str) or len(other_task) > 64:
            return None
        if canon_actions is None:
            return None
        out.append((canon_teacher, other_task, canon_actions))
    return out


def validate(
    teacher_id: object,
    task: object,
    actions: object,
    existing: list[tuple[str, str, list[str]]] | None = None,
) -> Verdict:
    """Validate one demonstration.

    `existing` is a list of (teacher_id, task_id, actions) already in
    the dataset, used for originality/plagiarism checks. Never raises
    on hostile input and never echoes raw input into reasons.
    """
    canon_teacher = canonical_id(teacher_id)
    task_id = task.task_id if isinstance(task, Task) and isinstance(task.task_id, str) else ""
    if canon_teacher is None:
        return Verdict("", task_id, 0.0, False, ("invalid_teacher",))
    if not is_valid_task(task) or task.optimal_steps() <= 0:  # type: ignore[union-attr]
        # Invalid or unreachable task: trivial/empty/spoofed layouts
        # must not mint accepted demonstrations.
        return Verdict(canon_teacher, task_id, 0.0, False, ("invalid_task",))
    assert isinstance(task, Task)
    if isinstance(actions, (list, tuple)) and len(actions) > MAX_DEMO_ACTIONS:
        return Verdict(
            canon_teacher, task.task_id, 0.0, False, ("demonstration_too_large",)
        )
    canon_actions = canonical_actions(actions)
    if canon_actions is None:
        return Verdict(canon_teacher, task.task_id, 0.0, False, ("malformed_actions",))
    actions = canon_actions
    if len(actions) == 0:
        return Verdict(canon_teacher, task.task_id, 0.0, False, ("empty_demonstration",))
    baseline = _sanitize_existing(existing)
    if baseline is None:
        return Verdict(canon_teacher, task.task_id, 0.0, False, ("malformed_existing",))

    reasons: list[str] = []
    cheat = [a for a in actions if a in CHEAT_ACTIONS]
    result = replay(task, actions)
    optimal = task.optimal_steps() or 1

    # Components ------------------------------------------------------------
    success_pts = 40.0 if result.success else 0.0
    if result.success:
        eff_ratio = min(1.0, optimal / max(result.steps, 1))
    else:
        eff_ratio = 0.0
    efficiency_pts = 20.0 * eff_ratio
    moves = sum(1 for a in actions if a in ("up", "down", "left", "right"))
    jerk_ratio = result.direction_changes / moves if moves else 1.0
    smoothness_pts = 20.0 * max(0.0, 1.0 - jerk_ratio)
    safety_pts = max(0.0, 10.0 - 2.5 * result.collisions)

    originality_pts = 10.0
    plagiarized = False
    contained_duplicate = False
    normalized_actions = normalized(actions)
    for other_teacher, other_task, other_actions in baseline:
        if other_task != task.task_id or other_teacher == canon_teacher:
            continue
        sim, contained = _similarity_and_containment(
            normalized_actions, other_actions
        )
        if sim >= PLAGIARISM_SIMILARITY:
            plagiarized = True
            originality_pts = 0.0
            # No exact similarity in the reason: it is a probing oracle
            # for mutating a copy until it slips under the threshold.
            reasons.append("plagiarism_detected")
            break
        if contained >= PLAGIARISM_CONTAINMENT:
            # A padded copy (detour loops around a verbatim core) --
            # but also possibly an honest detour ending in the optimal
            # segment. Either way it adds no new data, so reject it as
            # a duplicate without branding the teacher a cheat/banning
            # them on containment alone.
            contained_duplicate = True
            originality_pts = 0.0
            reasons.append("duplicate_demonstration")
            break
        originality_pts = min(originality_pts, 10.0 * (1.0 - sim))

    components = {
        "success": round(success_pts, 2),
        "smoothness": round(smoothness_pts, 2),
        "efficiency": round(efficiency_pts, 2),
        "safety": round(safety_pts, 2),
        "originality": round(originality_pts, 2),
    }
    score = sum(components.values())

    is_cheat = bool(cheat) or plagiarized
    if cheat:
        reasons.append("cheat_action:" + ",".join(sorted(set(cheat))))
        score = min(score, 10.0)
    if result.illegal_actions:
        # Only whitelisted/internal tokens are named; raw unknown
        # actions are never echoed (log injection / giant strings).
        named = sorted(
            {
                a
                for a in result.illegal_actions
                if a in CHEAT_ACTIONS
                or a in ("grab_without_object", "drop_without_object")
            }
        )
        reasons.append("illegal_actions" + (":" + ",".join(named) if named else ""))
        score = min(score, 20.0)
    if plagiarized or contained_duplicate:
        score = min(score, 30.0)
    if not result.success:
        reasons.append("task_not_completed")
    if result.collisions:
        reasons.append(f"collisions_{result.collisions}")

    accepted = (
        score >= DATASET_THRESHOLD
        and result.success
        and not is_cheat
        and not contained_duplicate
        and not result.illegal_actions
    )
    if accepted:
        reasons.append("accepted_into_dataset")
    elif score < DATASET_THRESHOLD and not reasons:
        reasons.append("below_dataset_threshold")

    return Verdict(
        teacher_id=canon_teacher,
        task_id=task.task_id,
        score=round(score, 1),
        accepted=accepted,
        reasons=tuple(reasons),
        components=MappingProxyType(components),
        demo_id=demo_hash(task.task_id, actions)[:16],
        cheat=is_cheat,
    )
