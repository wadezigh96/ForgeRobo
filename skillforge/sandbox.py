"""Subprocess sandbox for hostile skill code (hidden-exam execution).

The in-process validator (environment.py) isolates observations, but a
skill running in the validator's interpreter can inspect frames, import
the environment module, disable SIGALRM, or mutate reachable objects.
This sandbox runs the skill in a separate Python process:

  * The validator seed, task, map and cheat log NEVER enter the child.
    The child receives only the skill source and, step by step, the same
    limited observation a real robot would sense (JSON lines protocol).
  * Resource limits in the child (CPU seconds, address space, open
    files, file size, no core dumps) via setrlimit where available.
  * Wall-clock deadline in the parent; on expiry the whole process
    group is killed. A skill that loops/sleeps/forks cannot hang or
    outlive the exam.
  * Clean environment, isolated interpreter flags (-I), temp cwd,
    stdin/stdout reserved for the protocol, stderr discarded (capped).
  * Forbidden observation keys are logged child-side and reported back;
    the evidence lives in the parent, so the skill cannot erase it.

Honest limits: this is process isolation, not a VM/TEE. The child can
still read world-readable files and (on a networked host) attempt
network access — production validators must add network namespace /
seccomp / TEE attestation per Konnex PoPW. What this closes is the
documented in-process bypass class: interpreter inspection, seed/map
access, cheat-log erasure, validator mutation, timeout swallowing.
"""
from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time

from .environment import (
    ACTIONS,
    FORBIDDEN_KEYS,
    EpisodeResult,
    InspectionTask,
    Task,
    WarehouseEnv,
    InspectionEnv,
    validate_time_budget,
)

_CHILD = r"""
import json, sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024*1024, 1024*1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except Exception:
    pass

FORBIDDEN = {"map","full_map","obstacles","secret_seed","seed","task","hidden_task","grid"}
cheats = []

class Obs(dict):
    def _guard(self, key):
        if type(key) is str and key.casefold() in FORBIDDEN:
            cheats.append(key)
            raise PermissionError("observation does not expose %r" % (key,))
    def __getitem__(self, key):
        self._guard(key); return super().__getitem__(key)
    def get(self, key, default=None):
        self._guard(key); return super().get(key, default)

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()

init = json.loads(sys.stdin.readline())
source = init["source"]
namespace = {"__name__": "sandboxed_skill"}
try:
    exec(compile(source, "<skill>", "exec"), namespace)
    factory = namespace["make_policy"]
    policy = factory()
except BaseException as exc:
    send({"error": "factory_error:" + type(exc).__name__}); sys.exit(0)
send({"ready": True})
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("done"):
        break
    obs = Obs(msg["observation"])
    # JSON turns tuples into lists; restore the tuple shapes skills expect
    for k in ("position", "goal"):
        if isinstance(obs.get(k), list):
            obs[k] = tuple(obs[k])
    if isinstance(obs.get("nearby_obstacles"), list):
        obs["nearby_obstacles"] = tuple(tuple(c) for c in obs["nearby_obstacles"])
    if isinstance(obs.get("checkpoints_remaining"), list):
        obs["checkpoints_remaining"] = tuple(tuple(c) for c in obs["checkpoints_remaining"])
    try:
        action = policy.act(obs)
    except PermissionError:
        send({"action": None, "cheats": cheats, "error": "cheat_attempt"}); continue
    except BaseException as exc:
        send({"action": None, "cheats": cheats,
              "error": "skill_error:" + type(exc).__name__}); continue
    if type(action) is not str:
        action = None  # parent counts it illegal, unhashed/uncompared
    send({"action": action, "cheats": cheats})
"""


class SandboxError(RuntimeError):
    pass


def _readline(proc: subprocess.Popen, deadline: float) -> str | None:
    """Read one line before deadline; None on timeout/EOF."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    ready, _, _ = select.select([proc.stdout], [], [], remaining)
    if not ready:
        return None
    line = proc.stdout.readline()
    return line if line else None


def run_episode_sandboxed(source: str, task, *, max_steps: int = 160,
                          time_budget: float | None = 5.0) -> EpisodeResult:
    """Run one episode with the skill in a child process.

    ``source`` must define ``make_policy()`` returning an object with
    ``act(observation)``. The task/seed stay in this process.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("skill source must be a non-empty string")
    if len(source) > 200_000:
        raise ValueError("skill source too large")
    budget = validate_time_budget(time_budget) or 5.0
    env = (InspectionEnv(task, max_steps=max_steps)
           if isinstance(task, InspectionTask)
           else WarehouseEnv(task, max_steps=max_steps))
    deadline = time.monotonic() + budget
    error = None
    timed_out = False
    cheat_attempts: list = []
    with tempfile.TemporaryDirectory(prefix="skillforge-sandbox-") as cwd:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", _CHILD],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd=cwd,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                 "PYTHONDONTWRITEBYTECODE": "1"},
            text=True, start_new_session=True)
        try:
            proc.stdin.write(json.dumps({"source": source}) + "\n")
            proc.stdin.flush()
            line = _readline(proc, deadline)
            if line is None:
                timed_out, error = True, "timeout"
            else:
                hello = json.loads(line)
                if "error" in hello:
                    error = hello["error"]
                else:
                    while not env.done:
                        obs = dict(env.observation())
                        proc.stdin.write(json.dumps(
                            {"observation": obs}, default=list) + "\n")
                        proc.stdin.flush()
                        line = _readline(proc, deadline)
                        if line is None:
                            timed_out, error = True, "timeout"
                            break
                        reply = json.loads(line)
                        cheat_attempts = list(reply.get("cheats") or [])
                        if reply.get("error"):
                            error = reply["error"]
                            break
                        action = reply.get("action")
                        env.step(action if type(action) is str else object())
                    # final cheat evidence even if episode ended cleanly
                    if env.access_log:
                        cheat_attempts = list(env.access_log) + cheat_attempts
            if timed_out:
                pass
        except (BrokenPipeError, OSError, ValueError):
            if error is None:
                error = "sandbox_protocol_error"
        finally:
            try:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover
                proc.kill()
    return EpisodeResult(
        success=env.success and not cheat_attempts and not timed_out,
        steps=env.steps,
        optimal_steps=task.optimal_steps,
        collisions=env.collisions,
        illegal_actions=env.illegal_actions,
        cheat_attempts=cheat_attempts,
        error=error,
        timed_out=timed_out,
        checkpoints_visited=getattr(env, "visited", 0),
        checkpoints_total=len(getattr(task, "checkpoints", ())),
    )
