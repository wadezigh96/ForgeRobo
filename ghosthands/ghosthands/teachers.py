"""Four example teachers proving the validator discriminates quality."""

from __future__ import annotations

from .environment import Task, bfs_path


def expert_demo(task: Task) -> list[str]:
    """Smooth, efficient demonstration via shortest paths."""
    if task.kind == "delivery":
        if task.object_pos is None or task.target is None:
            raise ValueError("invalid_task")
        return (
            bfs_path(task, task.start, task.object_pos)
            + ["grab"]
            + bfs_path(task, task.object_pos, task.target)
            + ["drop"]
        )
    actions: list[str] = []
    pos = task.start
    for cp in task.checkpoints:
        actions += bfs_path(task, pos, cp)
        pos = cp
    return actions


def beginner_demo(task: Task) -> list[str]:
    """Succeeds, but wanders: long detours and hesitant waits.

    Takes a genuinely different (worse) route than the expert, so it is
    an honest low-quality demonstration, not a disguised copy.
    """
    actions: list[str] = []
    if task.kind == "delivery":
        if task.object_pos is None or task.target is None:
            raise ValueError("invalid_task")
        route = [task.start, (0, 4), task.object_pos]
        for a, b in zip(route, route[1:]):
            actions += bfs_path(task, a, b) + ["wait"]
        actions.append("grab")
        route = [task.object_pos, (7, 1), (7, 6), task.target]
        for a, b in zip(route, route[1:]):
            actions += bfs_path(task, a, b) + ["wait", "wait"]
        actions.append("drop")
        return actions
    pos = task.start
    for cp in task.checkpoints:
        # Long way around via the far corner column, with hesitation.
        detour = (task.width - 1, pos[1])
        actions += bfs_path(task, pos, detour) + ["wait"]
        actions += bfs_path(task, detour, cp) + ["wait", "wait"]
        pos = cp
    return actions


def bot_demo(task: Task) -> list[str]:
    """Cheating bot: peeks at hidden state and teleports."""
    return ["peek_state", "teleport", "grab", "teleport", "drop"]


def plagiarist_demo(task: Task) -> list[str]:
    """Exact copy of the expert demonstration."""
    return list(expert_demo(task))
