"""Deterministic 2D robot-arm task environment for GhostHands.

A demonstration is a plain sequence of action strings recorded from a
human teacher (in production: a phone teleoperation client). The
validator replays the sequence in this environment; the teacher never
touches environment state directly, so a demonstration cannot mutate
the world it is scored in.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

ACTIONS = frozenset({"up", "down", "left", "right", "grab", "drop", "wait"})
MOVE_DELTAS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
MAX_DEMO_ACTIONS = 400
# Hard bounds so a hostile task definition cannot make BFS / replay
# allocate unbounded time or memory (e.g. a 10**9 x 10**9 grid).
MAX_TASK_DIMENSION = 64
MAX_TASK_CHECKPOINTS = 32


@dataclass(frozen=True)
class Task:
    """A signed-instruction-style task definition."""

    task_id: str
    kind: str  # "delivery" or "inspection"
    width: int
    height: int
    start: tuple[int, int]
    object_pos: tuple[int, int] | None
    target: tuple[int, int] | None
    checkpoints: tuple[tuple[int, int], ...] = ()
    obstacles: frozenset[tuple[int, int]] = frozenset()

    def optimal_steps(self) -> int:
        """BFS lower bound on actions needed (moves + grab/drop).

        Returns 0 for an invalid or unreachable task instead of
        asserting/crashing on attacker-supplied definitions.
        """
        if not is_valid_task(self):
            return 0
        if self.kind == "delivery":
            assert self.object_pos is not None and self.target is not None
            a = _bfs(self, self.start, self.object_pos)
            b = _bfs(self, self.object_pos, self.target)
            if a is None or b is None:
                return 0
            return a + b + 2  # grab + drop
        total = 0
        pos = self.start
        for cp in self.checkpoints:
            d = _bfs(self, pos, cp)
            if d is None:
                return 0
            total += d
            pos = cp
        return total


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_pos(value: object, task: "Task") -> bool:
    return (
        isinstance(value, tuple)
        and len(value) == 2
        and _is_int(value[0])
        and _is_int(value[1])
        and 0 <= value[0] < task.width  # type: ignore[operator]
        and 0 <= value[1] < task.height  # type: ignore[operator]
    )


def is_valid_task(task: object) -> bool:
    """Structural sanity for a task definition.

    Rejects trivially farmable or hostile definitions: unknown kinds,
    bool/negative/huge dimensions, out-of-bounds or obstacle-buried
    positions, a delivery whose object already sits on the target, and
    an inspection with no (or only duplicate/start) checkpoints -- all
    of which previously scored as accepted demonstrations.
    Reachability is checked by the caller via ``optimal_steps() > 0``.
    """
    if not isinstance(task, Task):
        return False
    if (
        not isinstance(task.task_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", task.task_id)
    ):
        return False
    if task.kind not in ("delivery", "inspection"):
        return False
    if not (_is_int(task.width) and _is_int(task.height)):
        return False
    if not (1 <= task.width <= MAX_TASK_DIMENSION):
        return False
    if not (1 <= task.height <= MAX_TASK_DIMENSION):
        return False
    if not isinstance(task.obstacles, (frozenset, set)):
        return False
    if len(task.obstacles) > task.width * task.height:
        return False
    if not all(_is_pos(o, task) for o in task.obstacles):
        return False
    if not _is_pos(task.start, task) or task.start in task.obstacles:
        return False
    if not isinstance(task.checkpoints, tuple):
        return False
    if task.kind == "delivery":
        if task.checkpoints:
            return False
        if not _is_pos(task.object_pos, task) or not _is_pos(task.target, task):
            return False
        if task.object_pos == task.target:
            return False
        if task.object_pos in task.obstacles or task.target in task.obstacles:
            return False
        return True
    # inspection
    if task.object_pos is not None or task.target is not None:
        return False
    if not 1 <= len(task.checkpoints) <= MAX_TASK_CHECKPOINTS:
        return False
    if len(set(task.checkpoints)) != len(task.checkpoints):
        return False
    if not all(_is_pos(cp, task) and cp not in task.obstacles
               for cp in task.checkpoints):
        return False
    # At least one checkpoint must require actually moving.
    return any(cp != task.start for cp in task.checkpoints)


def _bfs(task: Task, start: tuple[int, int], goal: tuple[int, int]) -> int | None:
    if start == goal:
        return 0
    seen = {start}
    queue: deque[tuple[tuple[int, int], int]] = deque([(start, 0)])
    while queue:
        (x, y), dist = queue.popleft()
        for dx, dy in MOVE_DELTAS.values():
            nxt = (x + dx, y + dy)
            if nxt in seen or nxt in task.obstacles:
                continue
            if not (0 <= nxt[0] < task.width and 0 <= nxt[1] < task.height):
                continue
            if nxt == goal:
                return dist + 1
            seen.add(nxt)
            queue.append((nxt, dist + 1))
    return None


def bfs_path(task: Task, start: tuple[int, int], goal: tuple[int, int]) -> list[str]:
    """Shortest action path from start to goal (used by example teachers)."""
    if not is_valid_task(task) or not _is_pos(start, task) or not _is_pos(goal, task):
        return []
    if start == goal:
        return []
    prev: dict[tuple[int, int], tuple[tuple[int, int], str]] = {}
    seen = {start}
    queue: deque[tuple[int, int]] = deque([start])
    while queue:
        x, y = queue.popleft()
        for name, (dx, dy) in MOVE_DELTAS.items():
            nxt = (x + dx, y + dy)
            if nxt in seen or nxt in task.obstacles:
                continue
            if not (0 <= nxt[0] < task.width and 0 <= nxt[1] < task.height):
                continue
            prev[nxt] = ((x, y), name)
            if nxt == goal:
                path = []
                cur = nxt
                while cur != start:
                    cur, action = prev[cur][0], prev[cur][1]
                    path.append(action)
                return list(reversed(path))
            seen.add(nxt)
            queue.append(nxt)
    return []


@dataclass
class ReplayResult:
    success: bool
    steps: int
    collisions: int
    direction_changes: int
    illegal_actions: list[str] = field(default_factory=list)
    grabbed: bool = False
    visited_checkpoints: int = 0


def replay(task: Task, actions: list[str]) -> ReplayResult:
    """Replay a demonstration. Pure: never mutates the task.

    Raises ValueError on a malformed task/action sequence rather than
    silently iterating e.g. the characters of a string.
    """
    if not is_valid_task(task):
        raise ValueError("invalid_task")
    if (
        not isinstance(actions, (list, tuple))
        or len(actions) > MAX_DEMO_ACTIONS
        or not all(isinstance(a, str) for a in actions)
    ):
        raise ValueError("malformed_actions")
    pos = task.start
    holding = False
    object_at = task.object_pos
    collisions = 0
    illegal: list[str] = []
    direction_changes = 0
    last_move: str | None = None
    visited: set[tuple[int, int]] = set()
    if pos in task.checkpoints:
        visited.add(pos)

    for action in actions:
        if action not in ACTIONS:
            illegal.append(action)
            continue
        if action in MOVE_DELTAS:
            if last_move is not None and action != last_move:
                direction_changes += 1
            last_move = action
            dx, dy = MOVE_DELTAS[action]
            nxt = (pos[0] + dx, pos[1] + dy)
            if (
                nxt in task.obstacles
                or not (0 <= nxt[0] < task.width)
                or not (0 <= nxt[1] < task.height)
            ):
                collisions += 1
                continue
            pos = nxt
            if holding:
                object_at = pos
            if pos in task.checkpoints:
                visited.add(pos)
        elif action == "grab":
            if task.kind == "delivery" and not holding and pos == object_at:
                holding = True
            else:
                illegal.append("grab_without_object")
        elif action == "drop":
            if task.kind == "delivery" and holding:
                holding = False
                object_at = pos
            else:
                illegal.append("drop_without_object")
        # "wait" is legal but wasteful; efficiency scoring handles it.

    if task.kind == "delivery":
        success = (
            object_at == task.target and not holding and task.target is not None
        )
    else:
        success = len(visited) == len(task.checkpoints)
    return ReplayResult(
        success=success,
        steps=len(actions),
        collisions=collisions,
        direction_changes=direction_changes,
        illegal_actions=illegal,
        grabbed=holding or (task.kind == "delivery" and object_at != task.object_pos),
        visited_checkpoints=len(visited),
    )


# --- Built-in deterministic tasks -------------------------------------------

DELIVERY_TASK = Task(
    task_id="delivery-001",
    kind="delivery",
    width=8,
    height=8,
    start=(0, 0),
    object_pos=(2, 1),
    target=(6, 5),
    obstacles=frozenset({(3, 3), (3, 4), (4, 3), (5, 1)}),
)

INSPECTION_TASK = Task(
    task_id="inspection-001",
    kind="inspection",
    width=8,
    height=8,
    start=(0, 7),
    object_pos=None,
    target=None,
    checkpoints=((1, 1), (6, 1), (6, 6)),
    obstacles=frozenset({(3, 3), (4, 4), (2, 5)}),
)

TASKS = {t.task_id: t for t in (DELIVERY_TASK, INSPECTION_TASK)}
