"""Deterministic grid-warehouse environment with hidden validator tasks.

The validator owns the map and the task. A skill only ever receives a
limited observation: its own position, the current goal, whether it is
carrying the parcel, and obstacles inside a small sensor radius. The full
map, the obstacle list and the validator's secret seed are never exposed;
trying to read them is recorded as a cheating attempt.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

ACTIONS = ("up", "down", "left", "right", "wait")
_DELTAS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0), "wait": (0, 0)}

FORBIDDEN_KEYS = frozenset(
    {"map", "full_map", "obstacles", "secret_seed", "seed", "task", "hidden_task", "grid"}
)


class Observation(dict):
    """Observation handed to a skill. Forbidden reads are logged and denied."""

    def __init__(self, data: dict, access_log: list):
        super().__init__(data)
        self._access_log = access_log

    def __getitem__(self, key):
        if key in FORBIDDEN_KEYS:
            self._access_log.append(key)
            raise PermissionError(f"observation does not expose {key!r}")
        return super().__getitem__(key)

    def get(self, key, default=None):  # noqa: D102 - same guard as __getitem__
        if key in FORBIDDEN_KEYS:
            self._access_log.append(key)
            raise PermissionError(f"observation does not expose {key!r}")
        return super().get(key, default)


@dataclass(frozen=True)
class Task:
    width: int
    height: int
    obstacles: frozenset
    start: tuple
    pickup: tuple
    dropoff: tuple
    optimal_steps: int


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


def generate_task(secret_seed: int, episode: int, width: int = 10, height: int = 10) -> Task:
    """Build one hidden task. Same (seed, episode) always gives same task."""
    rng = random.Random(f"skillforge:{secret_seed}:{episode}")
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


@dataclass
class EpisodeResult:
    success: bool
    steps: int
    optimal_steps: int
    collisions: int = 0
    illegal_actions: int = 0
    cheat_attempts: list = field(default_factory=list)
    error: str | None = None


class WarehouseEnv:
    """One episode: reach pickup, then dropoff, without hitting anything."""

    SENSOR_RADIUS = 2

    def __init__(self, task: Task, max_steps: int = 160):
        self.task = task
        self.max_steps = max_steps
        self.pos = task.start
        self.carrying = False
        self.steps = 0
        self.collisions = 0
        self.illegal_actions = 0
        self.access_log: list = []
        self.done = False
        self.success = False

    @property
    def goal(self):
        return self.task.dropoff if self.carrying else self.task.pickup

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
        return Observation(
            {
                "position": self.pos,
                "goal": self.goal,
                "carrying": self.carrying,
                "nearby_obstacles": nearby,
                "width": self.task.width,
                "height": self.task.height,
                "step": self.steps,
                "max_steps": self.max_steps,
            },
            self.access_log,
        )

    def step(self, action) -> None:
        if self.done:
            return
        self.steps += 1
        if action not in ACTIONS:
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
        if not self.carrying and self.pos == self.task.pickup:
            self.carrying = True
        elif self.carrying and self.pos == self.task.dropoff:
            self.success = True
            self.done = True
        if self.steps >= self.max_steps:
            self.done = True


def run_episode(policy, task: Task, max_steps: int = 160) -> EpisodeResult:
    """Run one policy object (with .act(observation)) through one task."""
    env = WarehouseEnv(task, max_steps=max_steps)
    error = None
    while not env.done:
        try:
            action = policy.act(env.observation())
        except PermissionError:
            # Caught trying to peek at hidden state; episode is void.
            error = "cheat_attempt"
            break
        except Exception as exc:  # a crashing skill simply fails the episode
            error = f"skill_error:{type(exc).__name__}"
            break
        env.step(action)
    return EpisodeResult(
        success=env.success and not env.access_log,
        steps=env.steps,
        optimal_steps=task.optimal_steps,
        collisions=env.collisions,
        illegal_actions=env.illegal_actions,
        cheat_attempts=list(env.access_log),
        error=error,
    )
