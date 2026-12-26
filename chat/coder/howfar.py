"""How far an image or video is, and how long it still takes (chat/SPEC.md §22). The engine only counts whole steps, and one step of a video takes half a
minute, so the time inside a step comes from how long steps take. Times are remembered in memory only: what somebody made leaves no trace on disk."""
from typing import Any

DECODING = ("tiling", "vae_decode")
LAST = ("encoding", "saving")


class HowFar:
    """Fed with the engine's events; `now(t)` answers {"pct", "left_s", "step", "steps"}. `t` is in seconds, from any clock."""

    def __init__(self, takes: dict[str, float], steps: int, rounds: int = 1) -> None:
        self.takes, self.steps, self.rounds = dict(takes), max(1, steps), max(1, rounds)       # seconds: {"text", "step", "decode"}
        self.phase = 0                                       # 0 reading the text, 1 drawing, 2 decoding, 3 the last bit
        self.began: list[float | None] = [None] * 4          # when each phase began
        self.done, self.of, self.since = 0, 0, 0.0           # counted in this phase, and when the last one was
        self.first: tuple[float, int] | None = None          # when the first step was done, and which one that was (a fast one can be missed)
        self.best = 0.0

    def heard(self, event: dict[str, Any], t: float) -> None:
        stage, at, of, turn = str(event.get("stage") or ""), int(event.get("at") or 0), int(event.get("of") or 0), int(event.get("pass") or 0)
        phase = 3 if stage in LAST else 2 if stage in DECODING else 1 if turn > 0 or stage == "sampling" else 0
        if self.began[0] is None:
            if stage in ("", "waiting", "queued"):
                return                                       # it didn't begin yet
            self.began[0] = self.since = t
        if phase > self.phase:
            self.phase, self.done, self.of, self.since = phase, 0, 0, t
            self.began[phase] = t
        if phase < self.phase:
            return                                           # loading a part again: not a step back
        done = 0
        if phase == 1:                                       # weights that load during a step have their own counts; those say nothing about the steps
            self.of = self.steps * self.rounds
            done = (min(max(turn, 1), self.rounds) - 1) * self.steps + (min(at, self.steps) if stage == "sampling" else 0)
        elif phase == 2 and of > 0:
            self.of, done = of, min(at, of)
        if done > self.done:
            self.done, self.since = done, t
            if phase == 1 and self.first is None:
                self.first = (t, done)

    def _step(self) -> float:
        """Seconds per step: this job's own speed, as soon as it has one. The first step doesn't count: the model often still loads during it."""
        if self.phase != 1 or self.first is None:
            return self.takes["step"]
        if self.done <= self.first[1]:                       # but it took at least as long as one without loading
            return min(self.takes["step"], (self.first[0] - (self.began[1] or 0.0)) / self.done)
        at, done = self.first
        return max(0.05, (self.since - at) / max(1, self.done - done))

    def left(self, t: float) -> float:
        def rest(whole: float) -> float:                     # of what runs now; when it takes longer than expected there is always a bit left
            return max(whole - (t - self.since), whole * 0.1)
        draw = self.steps * self.rounds
        if self.phase == 0:
            return rest(self.takes["text"]) + draw * self.takes["step"] + self.takes["decode"]
        if self.phase == 1:
            step = self._step()
            return (rest(step) + step * (draw - self.done - 1) if self.done < draw else 0.0) + self.takes["decode"]
        if self.phase == 2:
            begin = self.began[2] or t
            part = (self.since - begin) / self.done if self.done else self.takes["decode"] / (self.of or 1)
            return rest(part) + part * max(0, (self.of or 1) - self.done - 1)
        return 0.3

    def now(self, t: float) -> dict[str, Any]:
        begin = self.began[0]
        if begin is None:
            return {"pct": 0.0, "left_s": None, "step": 0, "steps": self.steps * self.rounds}
        left = self.left(t)
        self.best = max(self.best, min(99.0, 100 * (t - begin) / max(0.1, t - begin + left)))
        steps = self.steps * self.rounds
        return {"pct": round(self.best, 2), "left_s": round(left, 1), "step": min(self.done + 1, steps) if self.phase == 1 else steps if self.phase > 1 else 0, "steps": steps}

    def learned(self, t: float) -> dict[str, float] | None:
        """What this job teaches about the next one like it; None when it didn't finish."""
        a, b, c = self.began[0], self.began[1], self.began[2]
        if a is None or b is None or c is None or self.phase < 2:
            return None
        return {"text": max(0.2, b - a), "step": max(0.05, (c - b) / (self.steps * self.rounds)), "decode": max(0.2, (self.began[3] or t) - c)}
