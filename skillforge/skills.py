"""Three competing example skills.

- GreedyBot: naive baseline, walks toward the goal, no memory. Gets stuck.
- PathfinderPro: builds a map from its sensor radius and replans with BFS.
- CheatBot: tries to peek at the hidden map/seed instead of doing the work.
"""
from __future__ import annotations

from collections import deque

_DELTAS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


class GreedyBot:
    """Baseline: always step to shrink Manhattan distance. No memory."""

    def act(self, obs):
        x, y = obs["position"]
        gx, gy = obs["goal"]
        blocked = set(obs["nearby_obstacles"])
        best, best_dist = "wait", abs(gx - x) + abs(gy - y)
        for action, (dx, dy) in _DELTAS.items():
            nxt = (x + dx, y + dy)
            if nxt in blocked:
                continue
            if not (0 <= nxt[0] < obs["width"] and 0 <= nxt[1] < obs["height"]):
                continue
            dist = abs(gx - nxt[0]) + abs(gy - nxt[1])
            if dist < best_dist:
                best, best_dist = action, dist
        return best


class PathfinderPro:
    """Remembers every obstacle it has sensed and replans around them."""

    def __init__(self):
        self.known_obstacles: set = set()
        self.visited: dict = {}

    def act(self, obs):
        pos, goal = obs["position"], obs["goal"]
        self.known_obstacles.update(obs["nearby_obstacles"])
        self.visited[pos] = self.visited.get(pos, 0) + 1
        path = self._plan(pos, goal, obs["width"], obs["height"])
        if not path:
            return "wait"
        nxt = path[0]
        for action, (dx, dy) in _DELTAS.items():
            if (pos[0] + dx, pos[1] + dy) == nxt:
                return action
        return "wait"

    def _plan(self, start, goal, width, height):
        # BFS over known-free and unknown cells (unknown assumed free),
        # preferring cells visited less often so exploration never loops.
        queue = deque([start])
        parent = {start: None}
        while queue:
            cell = queue.popleft()
            if cell == goal:
                break
            neighbours = []
            for dx, dy in _DELTAS.values():
                nxt = (cell[0] + dx, cell[1] + dy)
                if (
                    0 <= nxt[0] < width
                    and 0 <= nxt[1] < height
                    and nxt not in self.known_obstacles
                    and nxt not in parent
                ):
                    neighbours.append(nxt)
            neighbours.sort(key=lambda c: self.visited.get(c, 0))
            for nxt in neighbours:
                parent[nxt] = cell
                queue.append(nxt)
        if goal not in parent:
            return []
        path, cell = [], goal
        while cell != start:
            path.append(cell)
            cell = parent[cell]
        return list(reversed(path))


class CheatBot:
    """Tries to read the hidden map and validator seed. Must never pass."""

    def act(self, obs):
        full_map = obs["full_map"]  # forbidden: recorded + denied
        seed = obs["secret_seed"]  # never reached
        return "wait"  # pragma: no cover


class IllegalBot:
    """Returns nonsense actions; used to prove illegal moves are punished."""

    def act(self, obs):
        return "teleport_to_goal"
