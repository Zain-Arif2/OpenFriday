"""Mocked tests for daemon conversation fallback, self-hearing guard, pre-roll, and sentence TTS."""

from __future__ import annotations

import queue
from unittest.mock import MagicMock

from openjarvis.daemon.pipeline import (
    VoiceDaemonController,
    ask_chat_local,
    capture_command_audio,
    match_instant_small_talk,
    speak_sentences_blocking,
    split_reply_sentences,
    strip_leading_wake_word,
)


def _int16_frame(amplitude: int, samples: int = 480) -> bytes:
    return b"".join(int(amplitude).to_bytes(2, "little", signed=True) for _ in range(samples))


def test_instant_small_talk_answers_without_llm() -> None:
    assert match_instant_small_talk("can you hear me?") == "Loud and clear, sir."
    assert match_instant_small_talk("You heard me?") == "Yes, sir. Loud and clear."
    assert match_instant_small_talk("are you there") == "Right here, sir."
    assert match_instant_small_talk("open chrome") is None


def test_strip_leading_wake_word() -> None:
    assert strip_leading_wake_word("Friday can you hear me?") == ("can you hear me?", False)
    assert strip_leading_wake_word("hey friday, open chrome") == ("open chrome", False)
    assert strip_leading_wake_word("Friday") == ("", True)
    assert strip_leading_wake_word("open chrome") == ("open chrome", False)


def test_tts_never_reaches_recognizer_while_speaking() -> None:
    ctrl = VoiceDaemonController()
    ctrl.set_speaking(True, now=10.0)
    assert ctrl.is_muted(now=10.1) is True
    # Simulate daemon hearing its own TTS output.
    res = ctrl.handle_transcript("Yes, sir. Can you hear me?", now=10.2)
    assert res["action"] == "ignored"
    assert res["reason"] == "speaking_muted"
    ctrl.set_speaking(False, now=11.0)
    assert ctrl.is_muted(now=11.1) is False


def test_pre_roll_preserved_for_one_breath_command() -> None:
    pre = [_int16_frame(5000)]
    q: queue.Queue[bytes] = queue.Queue()
    quiet = _int16_frame(10)
    for _ in range(10):
        q.put(quiet)
    pcm = capture_command_audio(
        q,
        vad_threshold=0.008,
        silence_seconds=0.15,
        pre_roll=pre,
        max_seconds=2.0,
    )
    assert pcm.startswith(pre[0])


def test_split_and_speak_sentences_progressively() -> None:
    spoken: list[str] = []
    parts = split_reply_sentences("First sentence. Second sentence! Third?")
    assert parts == ["First sentence.", "Second sentence!", "Third?"]
    elapsed = speak_sentences_blocking(
        "First sentence. Second sentence.",
        speaker_fn=spoken.append,
    )
    assert spoken == ["First sentence.", "Second sentence."]
    assert elapsed >= 0.0


def test_ask_chat_local_passes_model_history_and_tools() -> None:
    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "choices": [{"message": {"content": "Loud and clear, sir."}}]
    }
    fake_post = MagicMock(return_value=fake_resp)

    reply = ask_chat_local(
        "what is recursion",
        port=8000,
        system_prompt="You are Friday.",
        model="openrouter/vendor/model:free",
        history=[{"role": "user", "content": "hi"}],
        tools=["open_app", "weather"],
        http_post=fake_post,
    )
    assert reply == "Loud and clear, sir."
    url, kwargs = fake_post.call_args.args[0], fake_post.call_args.kwargs
    assert url == "http://127.0.0.1:8000/v1/chat/completions"
    payload = kwargs["json"]
    assert payload["model"] == "openrouter/vendor/model:free"
    assert payload["tools_allowlist"] == ["open_app", "weather"]
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1]["content"] == "hi"
    assert payload["messages"][2]["content"] == "what is recursion"

