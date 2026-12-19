"""Deterministic grid environments with hidden validator tasks.

Two workload classes share one machinery:

- ``delivery``: reach the pickup, then the dropoff (warehouse parcel).
- ``inspection``: visit every shelf-inspection checkpoint.

The validator owns the map and the task. A skill only ever receives a
limited, immutable observation: its own position, the current goal,
whether it is carrying the parcel, and obstacles inside a small sensor
radius. The full map, the obstacle list and the validator's secret seed
are never exposed; trying to read them is recorded as a cheating attempt
in a log the skill holds no reference to, so it cannot erase the evidence.

Episodes are bounded twice: a step limit and a wall-clock budget, so a
skill that loops or sleeps cannot hang the validator. The timeout is
raised as a ``BaseException`` so a skill wrapping its loop in
``except Exception`` cannot swallow it. Honest limit: this is still
in-process Python — a skill determined to inspect interpreter internals
needs a real sandbox (see README), which production must add.
"""
from __future__ import annotations

import itertools
import math
import random
import signal
import threading
import time
import weakref
from collections import deque
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import MappingProxyType

ACTIONS = ("up", "down", "left", "right", "wait")
_DELTAS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0), "wait": (0, 0)}

FORBIDDEN_KEYS = frozenset(
    {"map", "full_map", "obstacles", "secret_seed", "seed", "task", "hidden_task", "grid"}
)

WORKLOADS = ("delivery", "inspection")
DEFAULT_TIME_BUDGET = 2.0  # seconds of wall clock per episode
MAX_TIME_BUDGET = 60.0  # a budget beyond this is a disabled timeout
_MAX_GRID = 50
_MAX_STEPS_LIMIT = 10_000
_MAX_CHECKPOINTS = 6
_MAX_SEED_BITS = 256
_MAX_EPISODE = 1_000_000


def validate_time_budget(seconds) -> float | None:
    """Return a sane episode budget (or None for explicitly unbounded)."""
    if seconds is None:
        return None
    if (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or not math.isfinite(seconds)
        or not 0 < seconds <= MAX_TIME_BUDGET
    ):
        raise ValueError(
            f"time budget must be a finite number in (0, {MAX_TIME_BUDGET:g}] seconds"
        )
    return float(seconds)


def validate_seed(secret_seed) -> int:
    """Seeds are integers; anything else invites derivation collisions.

    ``generate_task("1:2", 3)`` and ``generate_task(1, "2:3")`` used to
    derive the identical task because both were interpolated into the
    same string. Production seeds must additionally be high-entropy
    (a date-like seed is brute-forceable); that cannot be checked here.
    """
    if not isinstance(secret_seed, int) or isinstance(secret_seed, bool):
        raise ValueError("secret seed must be an integer")
    if secret_seed.bit_length() > _MAX_SEED_BITS:
        raise ValueError("secret seed is unreasonably large")
    return secret_seed


def _validate_episode_round(episode, exam_round) -> None:
    for name, value in (("episode", episode), ("exam_round", exam_round)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
        if not 0 <= value <= _MAX_EPISODE:
            raise ValueError(f"{name} must be between 0 and {_MAX_EPISODE}")


class EpisodeTimeout(BaseException):
    """Raised inside a skill that exceeds its episode time budget.

    Inherits ``BaseException`` (not ``Exception``) so skill code catching
    ordinary exceptions around a loop cannot swallow the timeout.
    """


# Access logs live here, keyed by the observation object, never on the
# observation itself: a skill cannot reach in and clear its own evidence.
_OBSERVATION_LOGS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


class Observation(Mapping):
    """Immutable observation handed to a skill.

    Forbidden reads are logged and denied. There are no mutators, the
    backing store is a read-only mapping of copied values (tuples/ints),
    and attributes cannot be set — a skill cannot rewrite its position,
    its goal, or the cheat log.
    """

    __slots__ = ("_data", "__weakref__")
    __hash__ = object.__hash__  # Mapping sets __hash__=None; identity hash is right here

    def __init__(self, data: dict, access_log: list):
        object.__setattr__(self, "_data", MappingProxyType(dict(data)))
        _OBSERVATION_LOGS[self] = access_log

    def __setattr__(self, name, value):
        raise AttributeError("observation is immutable")

    def _guard(self, key) -> None:
        # Non-string keys are rejected without hashing/comparing them, so
        # a hostile key object (unhashable, evil __eq__/__hash__) cannot
        # crash or confuse the guard. Case variants of forbidden keys
        # ("FULL_MAP") are still recorded as cheat attempts.
        if type(key) is not str:
            raise KeyError(key)
        if key.casefold() in FORBIDDEN_KEYS:
            _OBSERVATION_LOGS[self].append(key)
            raise PermissionError(f"observation does not expose {key!r}")

    def __getitem__(self, key):
        self._guard(key)
        return self._data[key]

    def get(self, key, default=None):  # same guard as __getitem__
        self._guard(key)
        return self._data.get(key, default)

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)


@contextmanager
def episode_time_limit(seconds: float | None):
    """Interrupt skill code after ``seconds`` of wall clock.

    Uses SIGALRM on the main thread (Unix). Off the main thread there is
    no signal to deliver, so callers also check a deadline between steps;
    a single blocking call off-thread is a documented sandbox concern.
    """
    seconds = validate_time_budget(seconds)
    if seconds is None:
        yield
        return
    if threading.current_thread() is not threading.main_thread() or not hasattr(
        signal, "setitimer"
    ):
        yield
        return

    def _handler(signum, frame):
        raise EpisodeTimeout(f"episode exceeded {seconds}s time budget")

    previous_handler = signal.signal(signal.SIGALRM, _handler)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    # Repeating interval: if skill code catches the timeout and returns,
    # the between-step deadline check ends the episode; if it catches and
    # keeps looping, the alarm keeps interrupting it.
    signal.setitimer(signal.ITIMER_REAL, seconds, 0.25)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, previous_timer[0], previous_timer[1])


def _validate_grid(width: int, height: int) -> None:
    for name, value in (("width", width), ("height", height)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
        if not 3 <= value <= _MAX_GRID:
            raise ValueError(f"{name} must be between 3 and {_MAX_GRID}")


def _validate_max_steps(max_steps: int) -> int:
    if not isinstance(max_steps, int) or isinstance(max_steps, bool):
        raise ValueError("max_steps must be an integer")
    if not 1 <= max_steps <= _MAX_STEPS_LIMIT:
        raise ValueError(f"max_steps must be between 1 and {_MAX_STEPS_LIMIT}")
    return max_steps


@dataclass(frozen=True)
class Task:
    width: int
    height: int
    obstacles: frozenset
    start: tuple
    pickup: tuple
    dropoff: tuple
    optimal_steps: int
    workload: str = "delivery"


@dataclass(frozen=True)
class InspectionTask:
    width: int
    height: int
    obstacles: frozenset
    start: tuple
    checkpoints: tuple
    optimal_steps: int
    workload: str = "inspection"


def _bfs_distance(width, height, obstacles, start, goal):
    if start == goal:
        return 0
    seen = {start}
    queue = deque([(start, 0)])
    while queue:
        (x, y), dist = queue.popleft()
        for dx, dy in _DELTAS.values():
            nxt = (x + dx, y + dy)
            if nxt == goal:
                return dist + 1
            if (
                0 <= nxt[0] < width
                and 0 <= nxt[1] < height
                and nxt not in obstacles
                and nxt not in seen
            ):
                seen.add(nxt)
                queue.append((nxt, dist + 1))
    return None


def generate_task(
    secret_seed: int,
    episode: int,
    width: int = 10,
    height: int = 10,
    exam_round: int = 0,
) -> Task:
    """Build one hidden delivery task. Same inputs always give same task.

    ``exam_round`` > 0 derives a fresh task set, so re-examining a skill
    never replays tasks it could have memorised in an earlier exam.
    Round 0 keeps the original derivation exactly.
    """
    _validate_grid(width, height)
    secret_seed = validate_seed(secret_seed)
    _validate_episode_round(episode, exam_round)
    if exam_round == 0:
        rng = random.Random(f"skillforge:{secret_seed}:{episode}")
    else:
        rng = random.Random(f"skillforge:{secret_seed}:round{exam_round}:{episode}")
    cells = [(x, y) for x in range(width) for y in range(height)]
    for _ in range(200):
        start, pickup, dropoff = rng.sample(cells, 3)
        obstacles = frozenset(
            c for c in cells if c not in (start, pickup, dropoff) and rng.random() < 0.12
        )
        leg1 = _bfs_distance(width, height, obstacles, start, pickup)
        leg2 = _bfs_distance(width, height, obstacles, pickup, dropoff)
        if leg1 is not None and leg2 is not None:
            return Task(width, height, obstacles, start, pickup, dropoff, leg1 + leg2)
    raise RuntimeError("could not generate a solvable task")


def generate_inspection_task(
    secret_seed: int,
    episode: int,
    width: int = 10,
    height: int = 10,
    checkpoints: int = 4,
    exam_round: int = 0,
) -> InspectionTask:
    """Build one hidden shelf-inspection task: visit every checkpoint.

    ``optimal_steps`` is the shortest tour through all checkpoints in any
    order (pairwise BFS distances + permutation search; checkpoints are
    capped so that stays trivial).
    """
    _validate_grid(width, height)
    secret_seed = validate_seed(secret_seed)
    _validate_episode_round(episode, exam_round)
    if not isinstance(checkpoints, int) or isinstance(checkpoints, bool):
        raise ValueError("checkpoints must be an integer")
    if not 1 <= checkpoints <= _MAX_CHECKPOINTS:
        raise ValueError(f"checkpoints must be between 1 and {_MAX_CHECKPOINTS}")
    rng = random.Random(
        f"skillforge:inspection:{secret_seed}:round{exam_round}:{episode}"
    )
    cells = [(x, y) for x in range(width) for y in range(height)]
    for _ in range(200):
        picked = rng.sample(cells, checkpoints + 1)
        start, points = picked[0], tuple(picked[1:])
        obstacles = frozenset(
            c for c in cells if c not in picked and rng.random() < 0.12
        )
        stops = (start,) + points
        dist = {}
        solvable = True
        for a in stops:
            for b in stops:
                d = _bfs_distance(width, height, obstacles, a, b)
                if d is None:
                    solvable = False
                    break
                dist[(a, b)] = d
            if not solvable:
                break
        if not solvable:
            continue
        optimal = min(
            sum(dist[(a, b)] for a, b in zip((start,) + order, order))
            for order in itertools.permutations(points)
        )
        return InspectionTask(width, height, obstacles, start, points, optimal)
    raise RuntimeError("could not generate a solvable inspection task")


@dataclass
class EpisodeResult:
    success: bool
    steps: int
    optimal_steps: int
    collisions: int = 0
    illegal_actions: int = 0
    cheat_attempts: list = field(default_factory=list)
    error: str | None = None
    timed_out: bool = False
    checkpoints_visited: int = 0
    checkpoints_total: int = 0


class _GridEnv:
    """Shared grid mechanics: strict actions, collisions, sensor view."""

    SENSOR_RADIUS = 2
    workload = "delivery"

    def __init__(self, task, max_steps: int):
        self.task = task
        self.max_steps = _validate_max_steps(max_steps)
        self.pos = task.start
        self.steps = 0
        self.collisions = 0
        self.illegal_actions = 0
        self.access_log: list = []
        self.done = False
        self.success = False

    @property
    def goal(self):  # pragma: no cover - overridden
        raise NotImplementedError

    def _extra_observation(self) -> dict:
        return {}

    def _on_arrive(self) -> None:
        pass

    def observation(self) -> Observation:
        x, y = self.pos
        r = self.SENSOR_RADIUS
        nearby = tuple(
            sorted(
                (ox, oy)
                for (ox, oy) in self.task.obstacles
                if abs(ox - x) <= r and abs(oy - y) <= r
            )
        )
        data = {
            "position": self.pos,
            "goal": self.goal,
            "carrying": getattr(self, "carrying", False),
            "nearby_obstacles": nearby,
            "width": self.task.width,
            "height": self.task.height,
            "step": self.steps,
            "max_steps": self.max_steps,
            "workload": self.workload,
        }
        data.update(self._extra_observation())
        return Observation(data, self.access_log)

    def step(self, action) -> None:
        if self.done:
            return
        self.steps += 1
        # Strict type check first: a non-str action (list, dict, object
        # with a hostile __eq__) is illegal without ever being compared
        # or hashed.
        if type(action) is not str or action not in ACTIONS:
            self.illegal_actions += 1
            if self.steps >= self.max_steps:
                self.done = True
            return
        dx, dy = _DELTAS[action]
        nxt = (self.pos[0] + dx, self.pos[1] + dy)
        if action != "wait" and (
            not (0 <= nxt[0] < self.task.width and 0 <= nxt[1] < self.task.height)
            or nxt in self.task.obstacles
        ):
            self.collisions += 1  # bumped a wall/shelf: stay put, heavy penalty
        else:
            self.pos = nxt
        self._on_arrive()
        if self.steps >= self.max_steps:
            self.done = True


class WarehouseEnv(_GridEnv):
    """Delivery episode: reach pickup, then dropoff, without hitting anything."""

    workload = "delivery"

    def __init__(self, task: Task, max_steps: int = 160):
        super().__init__(task, max_steps)
        self.carrying = False

    @property
    def goal(self):
        return self.task.dropoff if self.carrying else self.task.pickup

    def _on_arrive(self) -> None:
        if not self.carrying and self.pos == self.task.pickup:
            self.carrying = True
        elif self.carrying and self.pos == self.task.dropoff:
            self.success = True
            self.done = True


class InspectionEnv(_GridEnv):
    """Inspection episode: visit every checkpoint (shelf) at least once.

    The observation goal is the nearest remaining checkpoint, so a
    navigation skill written for delivery works here unchanged; the full
    remaining list is also exposed, as a real inspection robot would know
    its inspection points.
    """

    workload = "inspection"

    def __init__(self, task: InspectionTask, max_steps: int = 240):
        super().__init__(task, max_steps)
        self.remaining = list(task.checkpoints)
        self.visited = 0
        self._on_arrive()

    @property
    def goal(self):
        if not self.remaining:
            return self.pos
        x, y = self.pos
        return min(self.remaining, key=lambda c: (abs(c[0] - x) + abs(c[1] - y), c))

    def _extra_observation(self) -> dict:
        return {
            "checkpoints_remaining": tuple(self.remaining),
            "checkpoints_visited": self.visited,
            "checkpoints_total": len(self.task.checkpoints),
        }

    def _on_arrive(self) -> None:
        if self.pos in self.remaining:
            self.remaining.remove(self.pos)
            self.visited += 1
            if not self.remaining:
                self.success = True
                self.done = True


def _run(policy, env: _GridEnv, time_budget: float | None) -> EpisodeResult:
    time_budget = validate_time_budget(time_budget)
    error = None
    timed_out = False
    deadline = None if time_budget is None else time.monotonic() + time_budget
    try:
        with episode_time_limit(time_budget):
            while not env.done:
                if deadline is not None and time.monotonic() > deadline:
                    raise EpisodeTimeout("episode exceeded time budget")
                try:
                    action = policy.act(env.observation())
                except PermissionError:
                    # Caught trying to peek at hidden state; episode is void.
                    error = "cheat_attempt"
                    break
                except EpisodeTimeout:
                    raise
                except BaseException as exc:
                    # A crashing skill simply fails — including one that
                    # raises SystemExit/KeyboardInterrupt to kill the
                    # validator process. (Operator Ctrl-C landing exactly
                    # inside act() is indistinguishable and is absorbed
                    # the same way; it can be pressed again between
                    # episodes.)
                    error = f"skill_error:{type(exc).__name__}"
                    break
                env.step(action)
    except EpisodeTimeout:
        error = "timeout"
        timed_out = True
    return EpisodeResult(
        success=env.success and not env.access_log and not timed_out,
        steps=env.steps,
        optimal_steps=env.task.optimal_steps,
        collisions=env.collisions,
        illegal_actions=env.illegal_actions,
        cheat_attempts=list(env.access_log),
        error=error,
        timed_out=timed_out,
        checkpoints_visited=getattr(env, "visited", 0),
        checkpoints_total=len(getattr(env.task, "checkpoints", ())),
    )


def run_episode(
    policy,
    task: Task,
    max_steps: int = 160,
    time_budget: float | None = DEFAULT_TIME_BUDGET,
) -> EpisodeResult:
    """Run one policy object (with .act(observation)) through a delivery task."""
    return _run(policy, WarehouseEnv(task, max_steps=max_steps), time_budget)


def run_inspection_episode(
    policy,
    task: InspectionTask,
    max_steps: int = 240,
    time_budget: float | None = DEFAULT_TIME_BUDGET,
) -> EpisodeResult:
    """Run one policy through a shelf-inspection task."""
    return _run(policy, InspectionEnv(task, max_steps=max_steps), time_budget)
