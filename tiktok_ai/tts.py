"""Thai voice-over with Microsoft Edge neural voices (free, needs internet)."""
from __future__ import annotations

import asyncio
import subprocess
import time
import wave
from pathlib import Path

import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
SAMPLE_RATE = 44100

VOICES = {
    "หญิง (Premwadee)": "th-TH-PremwadeeNeural",
    "ชาย (Niwat)": "th-TH-NiwatNeural",
    "หญิง (Achara)": "th-TH-AcharaNeural",
}


async def _speak(text: str, voice: str, rate: str, out: Path, pitch="+0Hz", volume="+0%") -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume).save(str(out))


def speak_line(text: str, voices: list[str], out_wav: Path, rate="+0%", pitch="+0Hz", volume="+0%",
               dead: set | None = None) -> str | None:
    """One line of dialogue. Tries each voice in order (skipping ones known to be down); returns the voice used."""
    dead = dead if dead is not None else set()
    mp3 = out_wav.with_suffix(".mp3")
    for v in voices:
        if v in dead:
            continue
        for attempt in range(2):
            try:
                asyncio.run(_speak(text, v, rate, mp3, pitch, volume))
                to_wav(mp3, out_wav)
                return v
            except Exception:
                time.sleep(1.0 * (attempt + 1))
        dead.add(v)
    return None


def to_wav(src: Path, dst: Path) -> None:
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
                    "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(dst)], check=True)


def silence_wav(dst: Path, seconds: float) -> None:
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * int(SAMPLE_RATE * seconds))


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def _speak_retry(text: str, voice: str, rate: str, mp3: Path, tries=3) -> None:
    for attempt in range(tries):  # the free service drops connections now and then
        try:
            asyncio.run(_speak(text, voice, rate, mp3))
            return
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(1.2 * (attempt + 1))


def synthesize(texts: list[str], workdir: Path, voice: str, rate: str = "+10%", log=print) -> list[Path]:
    """One WAV per scene, all in one voice. If the chosen voice is down, switch the whole clip to
    another Thai voice; if every voice fails, use silence sized to the text."""
    candidates = [voice] + [v for v in VOICES.values() if v != voice]
    last_err = None
    for v in candidates:
        out: list[Path] = []
        try:
            for i, text in enumerate(texts):
                mp3, wav = workdir / f"voice_{i}.mp3", workdir / f"voice_{i}.wav"
                _speak_retry(text, v, rate, mp3, tries=3 if v == voice else 2)
                to_wav(mp3, wav)
                out.append(wav)
            if v != voice:
                log(f"⚠️ เสียง {voice} ใช้ไม่ได้ตอนนี้ → เปลี่ยนเป็น {v}")
            return out
        except Exception as e:
            last_err = e
    log(f"⚠️ สร้างเสียงพากย์ไม่ได้ ({type(last_err).__name__}: {last_err}) → วิดีโอจะไม่มีเสียงพูด")
    out = []
    for i, text in enumerate(texts):
        wav = workdir / f"voice_{i}.wav"
        silence_wav(wav, max(2.0, len(text) * 0.09))
        out.append(wav)
    return out


def concat_with_gaps(wavs: list[Path], gap: float, dst: Path) -> list[float]:
    """Join scene WAVs with a short pause after each; return each scene's length (voice + gap)."""
    lengths = []
    pad = b"\x00\x00" * int(SAMPLE_RATE * gap)
    with wave.open(str(dst), "wb") as o:
        o.setnchannels(1); o.setsampwidth(2); o.setframerate(SAMPLE_RATE)
        for p in wavs:
            with wave.open(str(p), "rb") as w:
                o.writeframes(w.readframes(w.getnframes()))
                lengths.append(w.getnframes() / SAMPLE_RATE + gap)
            o.writeframes(pad)
    return lengths
