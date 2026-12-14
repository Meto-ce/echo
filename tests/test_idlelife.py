import random

from ui.idlelife import IdleLife


def run(alone_for, seconds=1.0, life=None):
    life = life or IdleLife(random.Random(7))
    t = 0.0
    while t < seconds:
        life.update(0.05, alone_for)
        t += 0.05
    return life


def test_someone_there_means_nothing_special():
    life = run(None, 2)
    assert life.phase == "none" and not life.asleep and life.drowsy < 0.05


def test_explores_then_gets_drowsy_then_sleeps():
    life = IdleLife(random.Random(3))
    phases = []
    for alone in (3, 12, 30, 50, 65, 80):
        run(alone, 1.5, life)
        phases.append(life.phase)
    assert phases == ["none", "explore", "explore", "drowsy", "drowsy", "asleep"]
    assert life.asleep and life.drowsy > 0.7


def test_exploring_moves_across_the_notch():
    life = IdleLife(random.Random(1))
    seen = set()
    for _ in range(400):
        life.update(0.05, 20.0)
        seen.add(round(life.roam, 1) > 0.3)
        seen.add(round(life.roam, 1) < -0.3)
    assert seen == {True, False}


def test_a_sleeper_wakes_by_itself_and_goes_back_to_sleep():
    life = IdleLife(random.Random(5))
    phases = []
    for _ in range(3000):                       # 150 s of sleeping
        life.update(0.05, 100.0)
        if not phases or phases[-1] != life.phase:
            phases.append(life.phase)
    assert phases[:3] == ["asleep", "stretch", "asleep"] and phases.count("stretch") >= 2


def test_being_seen_again_wakes_everything_up():
    life = run(100.0, 2)
    assert life.asleep
    life = run(None, 3, life)
    assert not life.asleep and life.drowsy < 0.1
