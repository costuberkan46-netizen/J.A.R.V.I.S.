"""Tests der Sprachsteuerung. Mikrofon, Wake Word, VAD, STT, TTS und Lautsprecher sind hier Test-Doubles;
die echten Modelle prüft scripts/bench_voice.py auf dem Zielsystem."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from jarvis.core import Jarvis
from jarvis.voice.service import LISTENING, MUTED, SPEAKING, STANDBY, VoiceComponents, VoiceService
from jarvis.voice.speech_text import SentenceChunker, clean_for_speech
from jarvis.voice.stt import Transcript, is_probable_hallucination
from jarvis.voice.vad import Rechunker, RecorderConfig, UtteranceRecorder

from .conftest import ScriptedProvider, call

# ---------------------------------------------------------------------- Satzzerlegung


def chunks(text: str, step: int = 5, **kw) -> list[str]:
    ch = SentenceChunker(**kw)
    out = []
    for i in range(0, len(text), step):  # wie beim Streaming: kleine Stücke
        out += ch.feed(text[i:i + step])
    return out + ch.flush()


def test_chunker_splits_sentences_while_streaming():
    ch = SentenceChunker()
    assert ch.feed("Alle Systeme laufen. Laufwerk C ist") == ["Alle Systeme laufen."]
    assert ch.feed(" voll! Soll ich aufräumen?") == ["Laufwerk C ist voll!"]
    assert ch.flush() == ["Soll ich aufräumen?"]


def test_chunker_respects_abbreviations_ordinals_and_decimals():
    text = "Das ist z. B. am 6. Dezember fällig. Version 3.5 läuft bzw. startet gleich. Dr. Müller kommt."
    assert chunks(text) == ["Das ist z. B. am 6. Dezember fällig.", "Version 3.5 läuft bzw. startet gleich.",
                            "Dr. Müller kommt."]


def test_chunker_skips_code_blocks():
    text = "Hier der Befehl:\n```powershell\nGet-Process | Sort CPU\n```\nDanach sehen Sie die Liste."
    out = chunks(text, step=3)
    assert out == ["Hier der Befehl:", "Danach sehen Sie die Liste."]
    assert not any("Get-Process" in o for o in out)


def test_chunker_cuts_long_first_sentence_at_clause_for_low_latency():
    text = ("Die Grafikkarte arbeitet mit voller Last, der Prozessor langweilt sich dagegen sichtlich, "
            "und der Arbeitsspeicher ist zu einem Drittel belegt")
    ch = SentenceChunker(first_min=60)
    first = ch.feed(text)
    assert first and first[0].endswith("Last,") or first[0].endswith("sichtlich,")
    assert "".join(first + ch.flush()).replace(" ", "") == text.replace(" ", "")


def test_clean_for_speech_removes_markdown_and_expands_units():
    md = "## Status\n- **CPU**: 12 %\n- Laufwerk C: 98 % voll, 3,2 GB frei, z. B. [Details](https://example.com/x)\n`code`"
    out = clean_for_speech(md, "de")
    assert "#" not in out and "*" not in out and "`" not in out and "https" not in out
    assert "12 Prozent" in out and "3,2 Gigabyte" in out and "zum Beispiel" in out and "Details" in out
    assert "62 degrees Celsius" in clean_for_speech("GPU at 62 °C", "en")


# ---------------------------------------------------------------------- Aufnahme / VAD-Logik
def _feed(rec: UtteranceRecorder, probs: list[float]) -> str:
    status = rec.status
    for p in probs:
        status = rec.push(np.full(512, int(p * 1000), dtype=np.int16), p)
    return status


def test_recorder_detects_utterance_with_pre_roll():
    rec = UtteranceRecorder(RecorderConfig(end_silence_ms=320, pre_roll_ms=96))
    assert _feed(rec, [0.0] * 10) == "waiting"
    assert _feed(rec, [0.9] * 20) == "recording"
    assert _feed(rec, [0.0] * 10) == "done"  # 10 × 32 ms ≥ 320 ms Stille
    audio = rec.audio()
    # 3 Blöcke Vorlauf + 20 Sprache + Stille gekürzt auf ≤ 200 ms
    assert 23 * 512 <= len(audio) <= (23 + 7) * 512
    assert audio.dtype == np.float32


def test_recorder_timeout_short_noise_and_max_length():
    rec = UtteranceRecorder(RecorderConfig(start_timeout_s=0.5))
    assert _feed(rec, [0.0] * 20) == "timeout"
    rec = UtteranceRecorder(RecorderConfig(end_silence_ms=200, min_speech_ms=200))
    assert _feed(rec, [0.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]) == "waiting"  # Knacken ≠ Äußerung
    rec = UtteranceRecorder(RecorderConfig(max_s=1.0))
    assert _feed(rec, [0.9] * 40) == "done"


def test_recorder_ignores_initial_echo():
    rec = UtteranceRecorder(RecorderConfig(ignore_initial_ms=320, end_silence_ms=320))
    assert _feed(rec, [0.9] * 10) == "waiting"  # Nachhall der eigenen Ausgabe
    assert _feed(rec, [0.9] * 5) == "recording"


def test_rechunker():
    r = Rechunker(512)
    assert r.push(np.zeros(1280, np.int16)) and len(r.buf) == 256
    assert len(r.push(np.zeros(1280, np.int16))) == 3 and len(r.buf) == 0


def test_hallucination_filter():
    assert is_probable_hallucination("Untertitel im Auftrag des ZDF für funk, 2017")
    assert is_probable_hallucination("...")
    assert not is_probable_hallucination("Wie spät ist es?")
    assert not is_probable_hallucination("Danke.")  # echtes „Danke“ bleibt
    assert is_probable_hallucination("Vielen Dank.", no_speech_prob=0.5)


# ---------------------------------------------------------------------- Gesprächsablauf mit Test-Doubles
WAKE, SPEECH, SILENCE = 1000, 500, 0


def frame(kind: int) -> np.ndarray:
    return np.full(1280, kind, dtype=np.int16)


class FakeMic:
    def __init__(self, frames=None):
        self.frames = list(frames or [])
        self.is_open = False
        self.opened = 0
        self.device = None

    def open(self):
        self.is_open = True
        self.opened += 1

    def close(self):
        self.is_open = False

    async def read(self, timeout=None):
        await asyncio.sleep(0 if self.frames else 0.01)
        return self.frames.pop(0) if self.frames else None


class FakeWake:
    threshold = 0.5

    def __init__(self):
        self.resets = 0

    def process(self, f):
        return 1.0 if f[0] == WAKE else 0.0

    def reset(self):
        self.resets += 1


class FakeVAD:
    def __call__(self, chunk):
        return 0.9 if chunk[0] == SPEECH else 0.0

    def reset(self):
        pass


class FakeSTT:
    def __init__(self, text="Wie spät ist es?", language="de"):
        self.text, self.language, self.calls = text, language, 0

    def transcribe(self, audio):
        self.calls += 1
        return Transcript(self.text, self.language, 0.99, len(audio) / 16000, 5.0, "fake")


class FakeTTS:
    def __init__(self):
        self.spoken: list[tuple[str, str]] = []

    def synthesize(self, text, lang):
        self.spoken.append((text, lang))
        return np.zeros(2205, dtype=np.float32), 22050


class FakeSpeaker:
    def __init__(self, block=False):
        self.block = block
        self.played = 0
        self.aborted = False
        self._release = asyncio.Event()

    async def play(self, audio, rate):
        if self.aborted:
            return False
        self.played += 1
        if self.block:
            await self._release.wait()
        return not self.aborted

    async def finish(self):
        pass

    def abort(self):
        self.aborted = True
        self._release.set()

    def reset(self):
        self.aborted = False
        self._release = asyncio.Event()


def make_service(settings, script, stt=None, speaker=None, confirmer=None, mic=None):
    settings.voice_earcons = False
    p = ScriptedProvider(script)
    j = Jarvis(settings, providers={"ollama": p})
    tts = FakeTTS()
    comps = VoiceComponents(mic=mic or FakeMic(), speaker=speaker or FakeSpeaker(), wake=FakeWake(), vad=FakeVAD(),
                            stt=stt or FakeSTT(), tts=tts)
    events: list[dict] = []
    svc = VoiceService(j, comps, emit=events.append, confirmer=confirmer)
    return svc, p, tts, events


async def speak_command(svc, speech_frames=10, silence_frames=12):
    svc.state = STANDBY
    await svc.on_frame(frame(WAKE))
    assert svc.state == LISTENING
    for f in [SPEECH] * speech_frames + [SILENCE] * silence_frames:
        await svc.on_frame(frame(f))
        if svc._turn:
            break


def test_voice_turn_end_to_end(settings):
    async def go():
        svc, p, tts, events = make_service(settings, ["Es ist zwölf Uhr, Sir. Zeit für eine Pause."])
        await speak_command(svc)
        assert svc._turn is not None
        await svc._turn
        return svc, p, tts, events
    svc, p, tts, events = asyncio.run(go())
    # Antwort wurde satzweise gesprochen, in der erkannten Sprache
    assert tts.spoken == [("Es ist zwölf Uhr, Sir.", "de"), ("Zeit für eine Pause.", "de")]
    # Danach Nachlauf: Folgefrage ohne Wake Word möglich
    assert svc.state == LISTENING and svc._followup
    # Sprachkanal erreicht das Modell als Stilhinweis; Nachricht ist als gesprochen markiert
    system = p.calls[0][1][0].content
    assert "Gesprächsform" in system and "vorgelesen" in system
    hist = svc.jarvis.memory.recent_messages(svc.conversation_id)
    assert hist[0]["content"] == "Wie spät ist es?" and '"channel": "voice"' in hist[0]["meta"]
    m = next(e for e in events if e["type"] == "voice_metrics")
    assert m["stt_ms"] == 5 and m["first_audio_ms"] is not None and m["model"] == "ollama:fast-model"
    assert any(e["type"] == "voice_transcript" and e["usable"] for e in events)


def test_followup_timeout_returns_to_standby(settings):
    async def go():
        svc, *_ = make_service(settings, ["Erledigt."])
        settings.voice_followup_s = 0.5
        await speak_command(svc)
        await svc._turn
        for _ in range(12):  # 12 × 80 ms Stille > 0,5 s + 250 ms Echo-Schutz
            await svc.on_frame(frame(SILENCE))
        return svc
    assert asyncio.run(go()).state == STANDBY


def test_english_question_gets_english_voice(settings):
    async def go():
        svc, p, tts, _ = make_service(settings, ["It is noon, sir."], stt=FakeSTT("What time is it?", "en"))
        await speak_command(svc)
        await svc._turn
        return tts
    assert asyncio.run(go()).spoken == [("It is noon, sir.", "en")]


def test_unusable_transcript_does_not_reach_model(settings):
    async def go():
        svc, p, tts, _ = make_service(settings, ["sollte nicht kommen"], stt=FakeSTT("Untertitel im Auftrag des ZDF"))
        await speak_command(svc)
        await svc._turn
        return svc, p, tts
    svc, p, tts = asyncio.run(go())
    assert p.calls == [] and tts.spoken == []
    assert svc.state == LISTENING  # erneut zuhören statt zu raten


def test_barge_in_with_wake_word_stops_speech(settings):
    async def go():
        speaker = FakeSpeaker(block=True)
        svc, p, tts, events = make_service(settings, ["Ein sehr langer Vortrag beginnt. Und geht weiter."],
                                           speaker=speaker)
        await speak_command(svc)
        for _ in range(300):  # STT läuft in einem Thread – kurz warten, bis gesprochen wird
            await asyncio.sleep(0.01)
            if svc.state == SPEAKING:
                break
        assert svc.state == SPEAKING and speaker.played == 1
        await svc.on_frame(frame(WAKE))  # Nutzer unterbricht mit „Hey Jarvis“
        return svc, speaker, events
    svc, speaker, events = asyncio.run(go())
    assert svc.state == LISTENING and not svc._followup
    assert any(e["type"] == "voice_wake" and e.get("barge_in") for e in events)
    assert speaker.played == 1  # zweiter Satz wurde nicht mehr abgespielt


def test_confirmation_is_never_given_by_voice(settings):
    """Stufe-3-Aktion im Sprachmodus: Hinweis wird gesprochen, freigegeben wird nur über den Bestätigungskanal."""
    async def go(confirmer):
        svc, p, tts, events = make_service(settings, [[call("run_shell", command="echo hi")], "Nicht ausgeführt."],
                                           confirmer=confirmer)
        await speak_command(svc)
        await svc._turn
        return tts, events
    asked = []

    async def deny(req):
        asked.append(req.tool)
        return False
    tts, events = asyncio.run(go(deny))
    assert asked == ["run_shell"]
    assert any("Bestätigung" in t for t, _ in tts.spoken)
    end = next(e for e in events if e["type"] == "tool_end")
    assert not end["ok"] and end["denied"]
    # Ohne Bestätigungskanal (z. B. kein HUD offen) wird abgelehnt
    tts, events = asyncio.run(go(None))
    assert next(e for e in events if e["type"] == "tool_end")["denied"]


def test_mic_off_file_closes_microphone(settings):
    async def go():
        mic = FakeMic([frame(SILENCE)] * 3)
        svc, *_ = make_service(settings, [], mic=mic)
        svc.set_muted(True, via="test")
        task = asyncio.create_task(svc.run())
        await asyncio.sleep(0.05)
        state_muted, opened_while_muted = svc.state, mic.opened
        svc.set_muted(False, via="test")
        await asyncio.sleep(0.4)
        state_after, open_after = svc.state, mic.is_open
        svc.set_muted(True, via="test")
        await asyncio.sleep(0.4)
        closed = not mic.is_open
        svc.stop()
        await task
        return state_muted, opened_while_muted, state_after, open_after, closed, svc
    state_muted, opened_while_muted, state_after, open_after, closed, svc = asyncio.run(go())
    assert state_muted == MUTED and opened_while_muted == 0
    assert state_after == STANDBY and open_after
    assert closed and svc.state == "off"
    audit = [e["event"] for e in svc.jarvis.audit.tail(10)]
    assert "mic_off" in audit and "mic_on" in audit


@pytest.mark.parametrize("cmd", [["mic", "off"], ["mic", "on"]])
def test_cli_mic_switch(cmd, settings, monkeypatch, capsys):
    from jarvis import cli

    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    assert cli.main(cmd) == 0
    assert settings.mic_off_path.exists() == (cmd[1] == "off")
    assert ("AUS" in capsys.readouterr().out) == (cmd[1] == "off")


# ---------------------------------------------------------------------- Server/HUD-Anbindung
def test_server_voice_status_and_mic_switch(settings):
    import time

    from fastapi.testclient import TestClient

    from jarvis.server import create_app

    settings.voice_earcons = False
    j = Jarvis(settings, providers={"ollama": ScriptedProvider([])})
    comps = VoiceComponents(mic=FakeMic(), speaker=FakeSpeaker(), wake=FakeWake(), vad=FakeVAD(), stt=FakeSTT(),
                            tts=FakeTTS())
    client = TestClient(create_app(j, voice=True, voice_components=comps))
    h = {"Authorization": f"Bearer {settings.api_token}"}
    with client:
        for _ in range(100):
            st = client.get("/api/voice", headers=h).json()
            if st.get("enabled") and st.get("mic_open"):
                break
            time.sleep(0.02)
        assert st["enabled"] and st["state"] == "standby" and st["mic_open"] and not st["muted"]
        with client.websocket_connect(f"/ws?token={settings.api_token}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello" and hello["voice"]["enabled"] and hello["mic_off"] is False
            ws.send_json({"type": "mic", "on": False})
            seen = []
            while not any(e["type"] == "voice_mic" and not e["open"] for e in seen):
                seen.append(ws.receive_json())
            assert {"type": "voice_mic_switch", "muted": True} in seen
            assert settings.mic_off_path.exists() and not comps.mic.is_open
            ws.send_json({"type": "mic", "on": True})
            while not (seen[-1]["type"] == "voice_mic" and seen[-1]["open"]):
                seen.append(ws.receive_json())
            assert not settings.mic_off_path.exists() and comps.mic.is_open
        assert client.get("/api/health", headers=h).json()["voice"]["enabled"]
    assert not comps.mic.is_open  # Server beendet → Mikrofon geschlossen


def test_server_without_voice_models_reports_error(settings):
    from fastapi.testclient import TestClient

    from jarvis.server import create_app

    settings.data_dir.joinpath("models").mkdir(exist_ok=True)  # leer → Modelle fehlen
    j = Jarvis(settings, providers={"ollama": ScriptedProvider([])})
    client = TestClient(create_app(j, voice=True))
    h = {"Authorization": f"Bearer {settings.api_token}"}
    import time
    with client:
        for _ in range(100):
            st = client.get("/api/voice", headers=h).json()
            if st.get("error") and st["error"] != "wird geladen …":
                break
            time.sleep(0.02)
    assert not st["enabled"] and ("fehlen" in st["error"])


def test_hub_confirmation_needs_a_screen():
    from jarvis.security import ActionRequest, Level
    from jarvis.server.app import Hub

    async def go():
        hub = Hub()
        req = ActionRequest("run_shell", {"command": "dir"}, Level.CONFIRM, "Befehl ausführen: dir")
        assert await hub.confirm(req) is False  # kein HUD offen → abgelehnt
        sent = []

        async def client(ev):
            sent.append(ev)
            if ev["type"] == "confirm_request":
                asyncio.get_running_loop().call_soon(hub.resolve, ev["id"], True)
        hub.clients.add(client)
        ok = await hub.confirm(req)
        return ok, sent
    ok, sent = asyncio.run(go())
    assert ok and sent[0]["source"] == "voice" and sent[0]["tool"] == "run_shell"


def test_word_error_rate():
    from jarvis.voice.evaluate import word_error_rate

    assert word_error_rate("Mach die Lautstärke auf 30 Prozent.", "Mach die Lautstärke auf 30%.") == 0.0
    assert word_error_rate("Öffne den Ordner Downloads", "Öffne den Order Downloads") == 0.25
    assert word_error_rate("eins zwei", "eins zwei drei") == 0.5


def test_lexicon_fixes_english_words_for_german_voice():
    from jarvis.voice.tts import apply_lexicon
    out = apply_lexicon("Guten Abend, Sir. Hey Jarvis, wie spät ist es?", "de")
    # Satzzeichen bleiben im Lautblock, sonst verschluckt Piper die Pause
    assert out == "Guten Abend, [[sˈœːɾ.]] Hey [[dʒˈɑːvɪs,]] wie spät ist es?"
    assert apply_lexicon("Sir, J.A.R.V.I.S. ist bereit.", "de") == "[[sˈœːɾ,]] [[dʒˈɑːvɪs]] ist bereit."
    # Wortteile und andere Sprachen bleiben unverändert
    assert apply_lexicon("Sirius und Jarvisson", "de") == "Sirius und Jarvisson"
    assert apply_lexicon("Good evening, Sir.", "en") == "Good evening, Sir."


@pytest.mark.parametrize("text,kind", [
    ("Nein.", "dismiss"), ("Nein, nix, nix mehr.", "dismiss"), ("Danke, das war's.", "dismiss"),
    ("Stopp.", "dismiss"), ("That's all, thanks.", "dismiss"), ("Ciao!", "farewell"),
    ("Gute Nacht, Jarvis.", "farewell"), ("Ist das alles?", None), ("Nein, ich meinte das andere Laufwerk.", None),
    ("Ja.", None), ("Danke, mach das.", None), ("Wie spät ist es?", None),
])
def test_closing_kind(text, kind):
    from jarvis.voice.speech_text import closing_kind
    assert closing_kind(text) == kind


def test_dismissal_ends_conversation_without_answer(settings):
    async def go():
        svc, p, tts, events = make_service(settings, ["sollte nicht kommen"], stt=FakeSTT("Nein, nix mehr."))
        await speak_command(svc)
        await svc._turn
        return svc, p, tts, events
    svc, p, tts, events = asyncio.run(go())
    assert p.calls == [] and tts.spoken == []
    assert svc.state == STANDBY and any(e["type"] == "voice_end" for e in events)


def test_farewell_is_answered_then_standby(settings):
    async def go():
        svc, p, tts, events = make_service(settings, ["Gute Nacht, Sir."], stt=FakeSTT("Ciao!"))
        await speak_command(svc)
        await svc._turn
        return svc, tts
    svc, tts = asyncio.run(go())
    assert tts.spoken == [("Gute Nacht, Sir.", "de")]
    assert svc.state == STANDBY  # kein Nachlauf nach der Verabschiedung


# --------------------------------------------------------------------------- Pocket TTS: Text und Nachbearbeitung
@pytest.mark.parametrize("raw,spoken", [
    ("Laufwerk C: ist zu 96 % voll, 36,8 GB frei.",
     "Laufwerk Ze ist zu sechsundneunzig Prozent voll, sechsunddreißig Komma acht Gigabyte frei."),
    ("Am 07.12.2026 um 13:05 Uhr.", "Am siebten Dezember zweitausendsechsundzwanzig um dreizehn Uhr fünf."),
    ("Der 7. Dezember 1999.", "Der siebte Dezember neunzehnhundertneunundneunzig."),
    ("Stand 2026-12-07.", "Stand siebter Dezember zweitausendsechsundzwanzig."),
    ("Version 0.1.0 läuft.", "Version null Punkt eins Punkt null läuft."),
    ("Draußen -5 °C, morgen 2–4 Grad.", "Draußen minus fünf Grad Celsius, morgen zwei bis vier Grad."),
    ("1.234.567 Dateien, 1 Kern, 1 Minute.",
     "eine Million zweihundertvierunddreißigtausendfünfhundertsiebenundsechzig Dateien, ein Kern, eine Minute."),
    ("Es ist 1:16 Uhr.", "Es ist ein Uhr sechzehn."),
])
def test_spell_out_german(raw, spoken):
    from jarvis.voice.speech_text import spell_out
    assert spell_out(clean_for_speech(raw)) == spoken


def test_spell_out_english_and_untouched_text():
    from jarvis.voice.speech_text import spell_out
    assert spell_out("It is 7:05, 96 percent used.", "en") == "It is seven oh five, ninety-six percent used."
    # Wörter mit Großbuchstaben und Abkürzungen bleiben stehen
    assert spell_out("Die CPU und das RAM, Sir. A ist gut.") == "Die CPU und das RAM, Sir. A ist gut."


def _tone(sr: int, seconds: float, freq: float = 140.0) -> np.ndarray:
    t = np.arange(int(sr * seconds)) / sr
    # stimmhaft: Grundton mit Obertönen, wie ein Vokal
    return (0.3 * np.sin(2 * np.pi * freq * t) + 0.1 * np.sin(2 * np.pi * 2 * freq * t)).astype(np.float32)


def test_compress_pauses_shortens_breath_and_silence_but_keeps_speech():
    from jarvis.voice.tts import compress_pauses
    sr = 24000
    rng = np.random.default_rng(1)
    breath = (rng.standard_normal(int(sr * 0.6)) * 0.02).astype(np.float32)  # stimmloses Einatmen
    silence = np.zeros(int(sr * 0.9), np.float32)
    audio = np.concatenate([_tone(sr, 1.0), silence, breath, _tone(sr, 1.0), silence])
    out = compress_pauses(audio, sr, max_pause_ms=150)
    # 2 s Sprache bleiben, die 1,5 s Pause samt Atem schrumpfen auf ~0,15 s, das Ende auf ~0,12 s
    assert 2.2 <= len(out) / sr <= 2.5
    loud = lambda a: int((np.abs(a) > 0.05).sum())  # noqa: E731
    assert loud(out) >= 0.99 * loud(audio)  # Sprache nicht angeschnitten


def test_compress_pauses_keeps_short_gaps():
    from jarvis.voice.tts import compress_pauses
    sr = 24000
    audio = np.concatenate([_tone(sr, 0.5), np.zeros(int(sr * 0.12), np.float32), _tone(sr, 0.5)])
    assert len(compress_pauses(audio, sr)) == len(audio)  # 120 ms Wortpause bleibt


def test_time_stretch_changes_length_not_pitch():
    from jarvis.voice.tts import time_stretch
    sr = 24000
    audio = _tone(sr, 2.0, freq=200.0)
    out = time_stretch(audio, 1.25, sr)
    assert abs(len(out) - len(audio) / 1.25) <= sr * 0.01
    spec = np.abs(np.fft.rfft(out[sr // 4: sr // 4 + sr]))  # 1 s Ausschnitt → 1 Hz Auflösung
    assert abs(int(np.argmax(spec)) - 200) <= 2
    assert time_stretch(audio, 1.0, sr).shape == audio.shape


def test_tts_engine_selection(settings, monkeypatch):
    import dataclasses
    import importlib.util

    from jarvis.voice import models
    from jarvis.voice.tts import PiperTTS, PocketTTS, make_tts

    assert models.tts_engine(dataclasses.replace(settings, voice_tts_engine="piper")) == "piper"
    assert isinstance(make_tts(dataclasses.replace(settings, voice_tts_engine="pocket")), PocketTTS)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    auto = dataclasses.replace(settings, voice_tts_engine="auto")
    assert models.tts_engine(auto) == "piper" and isinstance(make_tts(auto), PiperTTS)


def test_pocket_tts_spells_out_and_postprocesses(settings, monkeypatch):
    from jarvis.voice import tts as tts_mod
    sr = 24000
    seen = []

    class FakeModel:
        sample_rate = sr

        def generate_audio(self, state, text):
            import torch
            seen.append(text)
            return torch.from_numpy(np.concatenate([_tone(sr, 1.0), np.zeros(sr, np.float32), _tone(sr, 1.0)]))

    pytest.importorskip("torch")
    p = tts_mod.PocketTTS(settings, speed=1.25, max_pause_ms=150)
    monkeypatch.setattr(p, "_model", lambda lang: (FakeModel(), None))
    audio, rate = p.synthesize("Noch 37 GB frei.", "de")
    assert seen == ["Noch siebenunddreißig GB frei."] and rate == sr  # GB ersetzt erst clean_for_speech
    assert p.prepare("Das RAM hat 16 Gigabyte, vom RAM ist 1 Terabyte frei.") == \
        "Der Arbeitsspeicher hat sechzehn Gigabaits, vom Arbeitsspeicher ist ein Terabaits frei."
    # 3 s → Pause gekürzt (~2,15 s) → 1,25-fach schneller (~1,7 s)
    assert 1.6 <= len(audio) / sr <= 1.8
