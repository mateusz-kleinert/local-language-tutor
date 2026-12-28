from tutor.audio import SAMPLE_RATE, _latest


def test_backlog_before_the_recording_is_dropped():
    backlog, live = b"\x01\x00" * SAMPLE_RATE * 5, b"\x02\x00" * SAMPLE_RATE * 2
    assert _latest(backlog + live, 2.0) == live


def test_short_recording_is_kept_whole():
    assert _latest(b"\x02\x00" * 100, 2.0) == b"\x02\x00" * 100
