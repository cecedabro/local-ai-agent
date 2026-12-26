"""The estimate behind the progress bar of Images (chat/SPEC.md §22). Human-owned."""
import pytest

from coder.howfar import HowFar

WAN = {"text": 4, "step": 35, "decode": 33}
# what the engine said during a real video of 5 seconds (2026-12-26): from then on this stage, pass, at, of
REAL = [(0, "waiting", 0, 0, 0), (0.5, "loading", 0, 35, 72), (3.1, "preparing", 1, 0, 0), (38.5, "sampling", 1, 1, 2), (71.8, "preparing", 2, 0, 0),
        (105.1, "sampling", 2, 1, 2), (139, "tiling", 2, 0, 10), *((139 + 3.3 * n, "tiling", 2, n, 10) for n in range(1, 10)), (171.6, "encoding", 2, 0, 0)]


def play(far, events, end, every=0.5):
    out, t, i = [], 0.0, 0
    while t <= end:
        while i + 1 < len(events) and events[i + 1][0] <= t:
            i += 1
        _, stage, turn, at, of = events[i]
        far.heard({"stage": stage, "pass": turn, "at": at, "of": of}, t)
        out.append((t, far.now(t)))
        t += every
    return out


@pytest.mark.parametrize("slower", [1, 0.6, 3])
def test_a_real_video_moves_all_the_time_and_never_back(slower):
    far = HowFar(WAN, 2, 2)
    seen = play(far, [(t * slower, *rest) for t, *rest in REAL], 172 * slower)
    pcts = [x["pct"] for _, x in seen]
    assert pcts[0] == 0 and pcts == sorted(pcts) and 97 <= pcts[-1] <= 99
    assert max(b - a for a, b in zip(pcts, pcts[1:])) < 6 * max(1, 1 / slower)                  # no big jumps
    if slower == 1:
        assert all(abs(x["pct"] - 100 * t / 172) < 5 for t, x in seen[4:])                       # as good as the clock
        assert all(abs(x["left_s"] - (172 - t)) < 12 for t, x in seen[4:])
    assert [x["step"] for _, x in seen if x["step"]] == sorted(x["step"] for _, x in seen if x["step"]) and seen[-1][1]["steps"] == 4


def test_a_part_that_hangs_keeps_moving_and_never_says_done():
    far = HowFar(WAN, 2, 2)
    seen = [x["pct"] for _, x in play(far, REAL[:3], 900, 5)]
    assert all(b > a for a, b in zip(seen[1:], seen[2:])) and seen[-1] < 95


def test_it_learns_only_from_a_job_that_finished():
    far = HowFar(WAN, 2, 2)
    play(far, [(t * 2, *rest) for t, *rest in REAL], 100)
    assert far.learned(100) is None
    far = HowFar(WAN, 2, 2)
    play(far, [(t * 2, *rest) for t, *rest in REAL], 344)
    took = far.learned(344)
    assert 66 < took["step"] < 70 and 60 < took["decode"] < 68


def test_waiting_in_the_queue_is_not_progress():
    far = HowFar(WAN, 2, 2)
    for t in range(0, 60, 5):
        far.heard({"stage": "queued"}, t)
        assert far.now(t) == {"pct": 0.0, "left_s": None, "step": 0, "steps": 4}


def test_odd_answers_of_the_engine():
    far = HowFar({"text": 1, "step": 1, "decode": 1}, 8)
    for t, e in enumerate([{"stage": "loading", "pass": None, "at": None, "of": None}, {"stage": "sampling", "at": 99, "of": 8}, {"stage": "loading", "at": 1, "of": 3}, {"stage": "something"}]):
        far.heard(e, t)
        assert 0 <= far.now(t)["pct"] <= 99


def test_a_model_that_loads_during_the_first_step_does_not_spoil_the_time_left():
    """A real image from cold (2026-12-26): the first step took 5 s with the loading, the others half a second. It said 29 s left."""
    far, left = HowFar({"text": 1.5, "step": 0.75, "decode": 1}, 8), []
    for t, stage, turn, at in [(0.5, "loading", 0, 0), (3, "preparing", 1, 0), (4, "loading", 1, 0), (7, "sampling", 1, 1), (7.5, "sampling", 1, 2), (8, "sampling", 1, 3), (9, "sampling", 1, 5)]:
        far.heard({"stage": stage, "pass": turn, "at": at, "of": 8 if stage == "sampling" else 1}, t)
        left.append(far.now(t)["left_s"])
    assert max(left) < 10 and left[3:] == sorted(left[3:], reverse=True)
