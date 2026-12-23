from __future__ import annotations

from unittest.mock import Mock

from openjarvis.cli.talk_cmd import (
    VK_CONTROL,
    VK_ESCAPE,
    VK_MENU,
    VK_SPACE,
    hotkey_is_held,
    run_talk_loop,
)


class FakeStream:
    def __init__(self, **kwargs):
        self.callback = kwargs["callback"]
        self.started = False
        self.closed = False

    def start(self):
        self.started = True
        self.callback(b"\x01\x00" * 40, 40, None, None)

    def stop(self):
        pass

    def close(self):
        self.closed = True


def test_hotkey_requires_all_three_keys() -> None:
    assert hotkey_is_held(lambda key: key in {VK_CONTROL, VK_MENU, VK_SPACE})
    assert not hotkey_is_held(lambda key: key != VK_MENU)


def test_talk_starts_capture_while_held_and_transcribes_after_release() -> None:
    tick = 0
    streams: list[FakeStream] = []

    def is_down(key: int) -> bool:
        if key == VK_ESCAPE:
            return tick >= 2
        return tick == 0 and key in {VK_CONTROL, VK_MENU, VK_SPACE}

    def stream_factory(**kwargs):
        stream = FakeStream(**kwargs)
        streams.append(stream)
        return stream

    def advance(_delay: float) -> None:
        nonlocal tick
        tick += 1

    ask = Mock(return_value="Friday reply")
    speak = Mock()
    console = Mock()
    session = object()
    run_talk_loop(
        console,
        session,
        is_down=is_down,
        stream_factory=stream_factory,
        transcribe_fn=lambda pcm, _session: "recognized phrase" if pcm else "",
        wav_fn=lambda pcm: pcm,
        ask_fn=ask,
        speak_fn=speak,
        sleep_fn=advance,
    )

    assert len(streams) == 1
    assert streams[0].started and streams[0].closed
    ask.assert_called_once_with("recognized phrase", agent="orchestrator", tools=None)
    speak.assert_called_once_with("Friday reply", console, session)
