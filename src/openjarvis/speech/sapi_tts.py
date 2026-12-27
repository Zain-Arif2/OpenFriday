"""Windows SAPI free offline TTS backend (pyttsx3 or PowerShell fallback)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import List

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult


@TTSRegistry.register("sapi")
class WindowsSAPITTSBackend(TTSBackend):
    """Synthesize speech offline on Windows via pyttsx3 or System.Speech."""

    backend_id = "sapi"

    def health(self) -> bool:
        if sys.platform != "win32":
            return False
        if importlib.util.find_spec("pyttsx3") is not None:
            return True
        return shutil.which("powershell") is not None

    def available_voices(self) -> List[str]:
        return []

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        if sys.platform != "win32":
            raise RuntimeError("Windows SAPI TTS is only available on Windows.")

        if not voice_id and importlib.util.find_spec("pyttsx3") is not None:
            voice_id = self._female_pyttsx3_voice()

        tmp_fd, tmp_name = tempfile.mkstemp(prefix="openfriday-tts-", suffix=".wav")
        os.close(tmp_fd)
        wav_path = Path(tmp_name)
        engine_used = "powershell-sapi"
        try:
            if importlib.util.find_spec("pyttsx3") is not None:
                engine_used = "pyttsx3"
                self._synthesize_pyttsx3(text, wav_path, voice_id=voice_id, speed=speed)
            else:
                self._synthesize_powershell(
                    text, wav_path, voice_id=voice_id, speed=speed
                )

            audio = wav_path.read_bytes()
            if not audio:
                raise RuntimeError("Windows SAPI TTS produced empty audio.")
            sample_rate = 22050
            try:
                with wave.open(str(wav_path), "rb") as wf:
                    sample_rate = wf.getframerate() or sample_rate
            except (wave.Error, OSError):
                pass
            return TTSResult(
                audio=audio,
                format="wav",
                voice_id=voice_id or "system default",
                sample_rate=sample_rate,
                metadata={"backend": self.backend_id, "engine": engine_used},
            )
        finally:
            try:
                wav_path.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _synthesize_pyttsx3(
        text: str, wav_path: Path, *, voice_id: str = "", speed: float = 1.0
    ) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        if voice_id:
            engine.setProperty("voice", voice_id)
        if speed != 1.0:
            base_rate = engine.getProperty("rate") or 175
            engine.setProperty("rate", max(80, min(350, int(base_rate * speed))))
        engine.save_to_file(text, str(wav_path))
        engine.runAndWait()

    @staticmethod
    def _female_pyttsx3_voice() -> str:
        import pyttsx3

        engine = pyttsx3.init()
        try:
            for voice in engine.getProperty("voices") or []:
                gender = str(getattr(voice, "gender", "")).casefold()
                if "female" in gender or gender == "1":
                    return str(getattr(voice, "id", ""))
        finally:
            engine.stop()
        raise RuntimeError("No female Windows SAPI voice is installed.")

    @staticmethod
    def _synthesize_powershell(
        text: str, wav_path: Path, *, voice_id: str = "", speed: float = 1.0
    ) -> None:
        # Pass text and output path through environment variables so untrusted
        # reply text is never interpolated into PowerShell source code.
        rate = max(-10, min(10, round((speed - 1.0) * 5)))
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$synth.Rate = [int]$env:OPENFRIDAY_TTS_RATE; "
            "if ($env:OPENFRIDAY_TTS_VOICE) { "
            "$synth.SelectVoice($env:OPENFRIDAY_TTS_VOICE) "
            "} "
            "else { "
            "  $female = $synth.GetInstalledVoices() | "
            "    Where-Object { $_.VoiceInfo.Gender -eq 'Female' } | "
            "    Select-Object -First 1; "
            "  if (-not $female) { "
            "throw 'No female Windows SAPI voice is installed.' "
            "}; "
            "  $synth.SelectVoice($female.VoiceInfo.Name) "
            "}; "
            "$synth.SetOutputToWaveFile($env:OPENFRIDAY_TTS_OUT); "
            "$synth.Speak($env:OPENFRIDAY_TTS_TEXT); "
            "$synth.Dispose()"
        )
        env = dict(os.environ)
        env["OPENFRIDAY_TTS_TEXT"] = text
        env["OPENFRIDAY_TTS_OUT"] = str(wav_path)
        env["OPENFRIDAY_TTS_VOICE"] = voice_id or ""
        env["OPENFRIDAY_TTS_RATE"] = str(rate)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            shell=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:300]
            raise RuntimeError(
                f"Windows SAPI PowerShell TTS failed: {detail or 'non-zero exit'}"
            )
