"""Customer feedback 14/12: voice not recognised, rehab time not announced on the speaker."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np


# ------------------------------------------------------------------ voice: loud micro is not rejected


def test_clipped_recording_is_kept_and_measured():
    from features.voice_assistant.local_voice.recorder import AudioRecorder

    r = AudioRecorder(10)
    r.rate = 16000
    t = np.arange(16000) / 16000
    speech = np.clip(2.0 * np.sin(2 * np.pi * 200 * t), -1.0, 1.0).astype(np.float32)  # heavy clipping
    r.chunks = [speech]
    audio = r.stop()
    assert len(audio) == 16000
    assert r.clip_ratio > 0.3


def test_empty_transcript_explains_loud_micro():
    from features.voice_assistant.local_voice.controller import VoiceSessionController

    assert "Microphone Boost" in VoiceSessionController._unheard({"hint": "giảm Microphone Boost"})
    assert "nói lại" in VoiceSessionController._unheard({})


# ------------------------------------------------------------------ rehab reminder speaks


class _Btn:
    def __init__(self, enabled=False):
        self.enabled = enabled

    def isEnabled(self):
        return self.enabled


def _window(routine_time="16:30", done=False):
    from apps.desktop.dashboard import DashboardWindow

    spoken = []
    w = SimpleNamespace(
        routine_time=routine_time, _last_16h_alert_date="", is_routine_mode=False, btn_stop=_Btn(),
        routine_steps=[{"id": "arm_raise", "target": 10}, {"id": "sit_to_stand", "target": 8},
                       {"id": "marching", "target": 15}],
        started=[],
    )
    w._rehab_done_today = lambda _day: done
    w._speak_reminder = spoken.append
    w._on_start_routine_mode = lambda: w.started.append(True)
    w.check = lambda now: DashboardWindow._check_16h_reminder(w, now)
    return w, spoken


def test_rehab_reminder_is_spoken_even_when_app_opens_late():
    w, spoken = _window("16:30")
    with patch("apps.desktop.dashboard.QMessageBox.question", return_value=16384) as ask:
        w.check(datetime(2026, 12, 14, 16, 29))
        assert not spoken and not ask.called
        w.check(datetime(2026, 12, 14, 16, 37))  # old code only fired at exactly 16:30
    assert len(spoken) == 1 and "Đến giờ tập" in spoken[0] and "8 lần đứng lên" in spoken[0]
    assert ask.called and w.started


def test_rehab_reminder_repeats_once_and_stops_when_done():
    w, spoken = _window("16:00")
    with patch("apps.desktop.dashboard.QMessageBox.question", return_value=65536):  # No
        w.check(datetime(2026, 12, 14, 16, 0))
        w.check(datetime(2026, 12, 14, 16, 5))
        w.check(datetime(2026, 12, 14, 16, 15))
        w.check(datetime(2026, 12, 14, 16, 20))
    assert len(spoken) == 2 and spoken[1].startswith("Nhắc lại")

    w2, spoken2 = _window("16:00", done=True)
    with patch("apps.desktop.dashboard.QMessageBox.question") as ask:
        w2.check(datetime(2026, 12, 14, 16, 1))
    assert not spoken2 and not ask.called


def test_rehab_reminder_window_closes_after_an_hour():
    w, spoken = _window("08:00")
    with patch("apps.desktop.dashboard.QMessageBox.question") as ask:
        w.check(datetime(2026, 12, 14, 9, 0))
    assert not spoken and not ask.called


# ------------------------------------------------------------------ desktop voice answers clock questions


class _Requests:
    def prune(self):
        return None


def _coordinator():
    from PyQt5.QtWidgets import QApplication
    from features.voice_assistant.local_rules.desktop import LocalRulesCoordinator

    QApplication.instance() or QApplication([])
    ctx = {"patient_id": "patient_001", "doses": [], "tab": 1, "running": False}
    dispatcher = SimpleNamespace(snapshot=lambda: ctx)
    coordinator = LocalRulesCoordinator(dispatcher, request_service=_Requests())
    messages = []
    coordinator.changed.connect(lambda state, message: messages.append((state, message)))
    return coordinator, ctx, messages


def test_desktop_rules_answer_what_time_is_it():
    """Field 14/12: the desktop answered "Chưa hiểu" to "mấy giờ rồi" (answers were wired only to the old path)."""
    coordinator, ctx, messages = _coordinator()
    with patch("features.voice_assistant.voice_ai.audio.tts_player.get_tts_coordinator") as tts:
        coordinator.route({"transcript": "MẤY GIỜ RỒI", "session_id": "s1", "is_final": True, "status": "completed"}, ctx)
    assert messages and messages[-1][0] == "routing_finished"
    assert "giờ" in messages[-1][1] and "phút" in messages[-1][1]
    tts.return_value.speak.assert_called_once()
    coordinator.closed = True
    coordinator.timer.stop()


def test_unknown_sentence_still_asks_for_a_choice():
    coordinator, ctx, messages = _coordinator()
    coordinator.route({"transcript": "con mèo màu xanh", "session_id": "s2", "is_final": True, "status": "completed"}, ctx)
    assert messages[-1] == ("routing_finished", "Chưa hiểu. Hãy chọn Bác sĩ / Người nhà / Hủy.")
    coordinator.closed = True
    coordinator.timer.stop()
