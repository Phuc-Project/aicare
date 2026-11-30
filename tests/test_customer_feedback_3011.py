"""Customer feedback 30/11.

1. Admin can view account passwords (encrypted copy, audited), including after login and reset.
2. Browser home device (/home): landmarks reach the same server brain, voice replies, call requests.
3. Desktop voice: loud recordings are decoded, no face needed to start.
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from cryptography.fernet import Fernet

from features.web_portal.api_router import ApiRouter
from features.web_portal.auth import AuthService
from shared.database.connection import UnifiedDatabaseManager
from shared.database.migrator import Migrator
from shared.services.credential_security import hash_password

ADMIN_PW = "Admin-Password-2026"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("AICARE_PASSWORD_VAULT_KEY", Fernet.generate_key().decode())
    db = UnifiedDatabaseManager(":memory:")
    Migrator(db).apply_all()
    now = datetime.now(timezone.utc).isoformat()
    if db.fetchone("SELECT 1 FROM users WHERE user_id='user_admin_001'"):
        db.execute("UPDATE users SET password_hash=?, email='admin@unifiedcare.local', is_active=1 WHERE user_id='user_admin_001'",
                   (hash_password(ADMIN_PW),))
    else:
        db.execute("INSERT INTO users (user_id, email, phone, full_name, password_hash, role, is_active, created_at) "
                   "VALUES ('user_admin_001','admin@unifiedcare.local','0900000000','Admin',?, 'admin',1,?)",
                   (hash_password(ADMIN_PW), now))
    router = ApiRouter(db, AuthService(db))
    code, data = router.handle_request("POST", "/api/auth/login", {}, {"email": "admin@unifiedcare.local", "password": ADMIN_PW})
    assert code == 200, data
    return db, router, data["token"]


def _login(router, email, password):
    return router.handle_request("POST", "/api/auth/login", {}, {"email": email, "password": password})


def test_admin_sees_password_of_created_caregiver_and_after_reset(env):
    db, router, token = env
    code, cg = router.handle_request("POST", "/api/admin/caregivers", {}, {
        "full_name": "Con Gái", "email": "con@example.com", "password": "Mat-khau-con-123"}, token=token)
    assert code == 201, cg
    code, data = router.handle_request("GET", f"/api/admin/users/{cg['user_id']}/password", {}, {}, token=token)
    assert code == 200 and data["password"] == "Mat-khau-con-123"
    users = router.handle_request("GET", "/api/admin/users", {}, {}, token=token)[1]["users"]
    assert {u["user_id"]: u["password_status"] for u in users}[cg["user_id"]] == "ok"

    code, _ = router.handle_request("POST", f"/api/admin/users/{cg['user_id']}/reset-password", {},
                                    {"new_password": "Mat-khau-moi-456"}, token=token)
    assert code == 200
    assert router.handle_request("GET", f"/api/admin/users/{cg['user_id']}/password", {}, {}, token=token)[1]["password"] == "Mat-khau-moi-456"
    audit = db.fetchall("SELECT action FROM audit_events WHERE action='VIEW_PASSWORD'")
    assert len(audit) == 2
    # the database never holds the plain password
    raw = db.fetchone("SELECT ciphertext FROM password_vault WHERE user_id=?", (cg["user_id"],))["ciphertext"]
    assert "Mat-khau" not in raw


def test_old_account_appears_after_login_and_change_elsewhere_is_reported(env):
    db, router, token = env
    now = datetime.now(timezone.utc).isoformat()
    db.execute("INSERT INTO users (user_id, email, phone, full_name, password_hash, role, is_active, created_at) "
               "VALUES ('user_old','old@example.com','','Cũ',?, 'caregiver',1,?)", (hash_password("Old-password-123"), now))
    data = router.handle_request("GET", "/api/admin/users/user_old/password", {}, {}, token=token)[1]
    assert data["status"] == "unknown" and "đăng nhập" in data["message"]
    assert _login(router, "old@example.com", "Old-password-123")[0] == 200
    assert router.handle_request("GET", "/api/admin/users/user_old/password", {}, {}, token=token)[1]["password"] == "Old-password-123"
    db.execute("UPDATE users SET password_hash=? WHERE user_id='user_old'", (hash_password("Changed-elsewhere-1"),))
    assert router.handle_request("GET", "/api/admin/users/user_old/password", {}, {}, token=token)[1]["status"] == "changed"


def test_non_admin_cannot_view_passwords(env):
    db, router, token = env
    code, cg = router.handle_request("POST", "/api/admin/caregivers", {}, {
        "full_name": "Con", "email": "c2@example.com", "password": "Mat-khau-con-123"}, token=token)
    cg_token = _login(router, "c2@example.com", "Mat-khau-con-123")[1]["token"]
    code, _ = router.handle_request("GET", "/api/admin/users/user_admin_001/password", {}, {}, token=cg_token)
    assert code == 403


# ------------------------------------------------------------------ browser home device


@pytest.fixture
def home(env):
    from shared.ai_runtime.device_api import BackendAIService, set_service

    db, router, token = env
    now = datetime.now(timezone.utc).isoformat()
    db.execute("INSERT INTO patients(patient_id, full_name) VALUES ('pat_web','Cụ Mây')")
    code, cg = router.handle_request("POST", "/api/admin/caregivers", {}, {
        "full_name": "Con Gái", "email": "home@example.com", "password": "Mat-khau-con-123", "patient_id": "pat_web"}, token=token)
    assert code == 201, cg
    service = BackendAIService(db)
    set_service(service)
    cg_token = _login(router, "home@example.com", "Mat-khau-con-123")[1]["token"]
    yield db, router, cg_token
    set_service(None)


def _standing(ts):
    pts = [[0.5, 0.5, 0.0, 0.9] for _ in range(33)]
    for i, y in ((0, .15), (11, .3), (12, .3), (23, .55), (24, .55), (25, .72), (26, .72), (27, .9), (28, .9)):
        pts[i] = [0.5 + (0.05 if i % 2 else -0.05), y, 0.0, 0.95]
    return {"ts": ts, "landmarks": pts, "image_width": 640, "image_height": 480}


def test_home_device_sends_landmarks_and_reads_commands(home):
    db, router, token = home
    t = datetime.now(timezone.utc).timestamp()
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/device/observations", {},
                                       {"observations": [_standing(t + i / 10) for i in range(10)]}, token=token)
    assert code == 200 and data["accepted"]["observations"] == 10
    code, data = router.handle_request("GET", "/api/patients/pat_web/ai/device/commands", {"after": "0"}, {}, token=token)
    assert code == 200 and "commands" in data and "holistic" in data["monitoring"]
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/device/observations", {},
                                       {"observations": [{"ts": t, "landmarks": [[0, 0, 0, 1]] * 5}]}, token=token)
    assert code == 422


def test_home_voice_answers_clock_and_asks_to_confirm_the_current_dose(home):
    db, router, token = home
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {}, {"text": "Mấy giờ rồi"}, token=token)
    assert code == 200 and data["reply"].startswith("Thưa bác, bây giờ là")
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {}, {"text": "Tôi đã uống thuốc rồi"}, token=token)
    assert code == 200 and "chưa có lượt thuốc" in data["reply"]


def test_home_voice_call_family_creates_a_request(home, monkeypatch):
    import shared.ai_runtime.home_web as home_web

    monkeypatch.setattr(home_web, "_deliver", lambda db, ids: None)
    db, router, token = home
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {}, {"text": "Gọi con giúp tôi"}, token=token)
    assert code == 200 and data["action"] == "confirm_request"  # nothing sent before the elder agrees
    assert db.fetchone("SELECT COUNT(*) AS n FROM voice_requests WHERE patient_id='pat_web'")["n"] == 0
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {},
                                       {"text": "Gọi con giúp tôi", "confirm": True}, token=token)
    assert code == 200, data
    assert data.get("requests"), data
    assert "Con Gái" in data["reply"]
    assert db.fetchone("SELECT COUNT(*) AS n FROM voice_requests WHERE patient_id='pat_web'")["n"] == 1


def test_clinician_cannot_act_as_home_device(home):
    from shared.ai_runtime.home_web import handle_home_route

    db, router, token = home
    db.execute("INSERT INTO users (user_id, email, phone, full_name, password_hash, role, is_active, created_at) "
               "VALUES ('user_doc','doc@example.com','','BS',?, 'clinician',1,?)",
               (hash_password("Doctor-pass-1234"), datetime.now(timezone.utc).isoformat()))
    code, _ = handle_home_route(db, None, "POST", ["home", "voice"], {}, {"text": "mấy giờ rồi"}, "pat_web", "user_doc")
    assert code == 403


def test_home_page_is_served_and_linked():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "features" / "web_portal"
    assert "/home" in (root / "server.py").read_text(encoding="utf-8")
    page = (root / "templates" / "home_device.html").read_text(encoding="utf-8")
    assert "/ai/device/observations" in page and "SpeechRecognition" in page and 'type="file"' in page
    assert 'href="/home"' in (root / "templates" / "portal_caregiver.html").read_text(encoding="utf-8")


# ------------------------------------------------------------------ desktop voice


def test_recorder_output_never_exceeds_full_scale_after_resampling():
    from features.voice_assistant.local_voice.recorder import AudioRecorder

    r = AudioRecorder(10)
    r.rate = 44100
    t = np.arange(44100) / 44100
    loud = np.clip(1.3 * np.sign(np.sin(2 * np.pi * 220 * t)), -0.999, 0.999).astype(np.float32)  # square wave rings
    r.chunks = [loud]
    audio = r.stop()
    assert np.max(np.abs(audio)) < 1.0


def test_noise_floor_is_not_learned_from_an_elder_who_starts_talking_at_once():
    from features.voice_assistant.local_voice.recorder import AudioRecorder

    r = AudioRecorder(10)
    r.rate = 16000
    speech = (0.2 * np.sin(np.arange(16000 * 2) * 0.07)).astype(np.float32)
    for chunk in np.array_split(speech, 40):
        r._vad(chunk)
    assert r._floor <= 0.02
    assert r._speech_started


def test_repeated_call_does_not_send_a_second_round_of_emails(home, monkeypatch):
    import shared.ai_runtime.home_web as home_web

    sent = []
    monkeypatch.setattr(home_web, "_deliver", lambda db, ids: sent.append(ids))
    db, router, token = home
    for _ in range(3):
        code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {},
                                           {"text": "Gọi con giúp tôi", "confirm": True}, token=token)
        assert code == 200
    assert db.fetchone("SELECT COUNT(*) AS n FROM voice_requests WHERE patient_id='pat_web'")["n"] == 1
    assert len(sent) == 1


def test_view_only_link_cannot_feed_device_data(home):
    db, router, token = home
    db.execute("UPDATE patient_caregivers SET can_edit_schedule=0 WHERE patient_id='pat_web'")
    t = datetime.now(timezone.utc).timestamp()
    code, _ = router.handle_request("POST", "/api/patients/pat_web/ai/device/observations", {},
                                    {"observations": [_standing(t)]}, token=token)
    assert code == 403
    code, _ = router.handle_request("GET", "/api/patients/pat_web/ai/device/commands", {"after": "0"}, {}, token=token)
    assert code == 200


def test_urgent_help_is_sent_without_confirmation(home, monkeypatch):
    import shared.ai_runtime.home_web as home_web

    monkeypatch.setattr(home_web, "_deliver", lambda db, ids: None)
    db, router, token = home
    code, data = router.handle_request("POST", "/api/patients/pat_web/ai/home/voice", {}, {"text": "Cứu tôi với"}, token=token)
    assert code == 200 and data.get("requests"), data


def test_typed_but_unapplied_password_is_never_shown_as_current(env):
    from shared.services.password_vault import remember, reveal

    db, router, token = env
    remember(db, "user_admin_001", "not-the-real-password")
    assert reveal(db, "user_admin_001").get("password") != "not-the-real-password"
