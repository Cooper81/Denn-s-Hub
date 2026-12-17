# Copyright (c) 2026 Cooper81 - MIT License
"""Corner-hold emergency exit: the state machine that decides when a finger has stayed in a corner long enough."""
from dennshub.touchexit import (ABS_MT_TRACKING_ID, ABS_MT_X, ABS_MT_Y, ABS_X, ABS_Y, BTN_TOUCH, EV_ABS, EV_KEY, EV_SYN, CornerHold)


def touch(d, x, y, t, mt=True):
    d.feed(EV_ABS, ABS_MT_X if mt else ABS_X, x, t)
    d.feed(EV_ABS, ABS_MT_Y if mt else ABS_Y, y, t)
    d.feed(EV_SYN, 0, 0, t)


def make():
    return CornerHold((0, 1023), (0, 599), hold_seconds=3.0)


def test_hold_in_a_corner_triggers_after_three_seconds():
    d = make()
    touch(d, 1000, 20, 10.0)
    assert not d.held(12.9)
    d.feed(EV_SYN, 0, 0, 13.0)  # screens repeat events while the finger rests
    assert d.held(13.1)


def test_every_corner_counts_so_rotation_does_not_matter():
    for x, y in ((5, 5), (1018, 5), (5, 595), (1018, 595)):
        d = make()
        touch(d, x, y, 0.0)
        assert d.held(3.1), (x, y)


def test_middle_of_the_screen_never_triggers():
    d = make()
    touch(d, 500, 300, 0.0)
    assert not d.held(60.0)


def test_edge_without_the_corner_never_triggers():
    d = make()
    touch(d, 1010, 300, 0.0)  # right edge, middle height
    assert not d.held(60.0)


def test_moving_out_of_the_corner_restarts_the_timer():
    d = make()
    touch(d, 1000, 20, 0.0)
    touch(d, 500, 300, 2.0)
    touch(d, 1000, 20, 2.5)
    assert not d.held(5.0) and d.held(5.6)


def test_lifting_the_finger_cancels_with_and_without_btn_touch():
    d = make()
    touch(d, 1000, 20, 0.0)
    d.feed(EV_KEY, BTN_TOUCH, 0, 1.0)
    d.feed(EV_SYN, 0, 0, 1.0)
    assert not d.held(10.0)
    d2 = make()
    touch(d2, 1000, 20, 0.0)
    d2.feed(EV_ABS, ABS_MT_TRACKING_ID, -1, 1.0)
    d2.feed(EV_SYN, 0, 0, 1.0)
    assert not d2.held(10.0)


def test_single_touch_screen_needs_btn_touch():
    d = make()
    d.feed(EV_KEY, BTN_TOUCH, 1, 0.0)
    touch(d, 1000, 20, 0.0, mt=False)
    assert d.held(3.1)


def test_degenerate_range_does_not_crash():
    d = CornerHold((0, 0), (0, 0))
    touch(d, 5, 5, 0.0)
    assert not d.held(10.0)
