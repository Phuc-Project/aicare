"""Demo accounts (feedback 14/12): the 9 accounts handed to the customer log in at the first try on any
fresh server (Render Free wipes its database on every wake-up), when AICARE_DEMO_PASSWORD is set."""

import pytest
from cryptography.fernet import Fernet

from features.web_portal.api_router import ApiRouter
from features.web_portal.auth import AuthService
from shared.database.connection import UnifiedDatabaseManager
from shared.database.migrator import Migrator
from shared.services.demo_accounts import DEMO_ACCOUNTS, ensure_demo_accounts

PW = "Demo-Password-2026"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("AICARE_PASSWORD_VAULT_KEY", Fernet.generate_key().decode())
    database = UnifiedDatabaseManager(":memory:")
    Migrator(database).apply_all()
    return database


def _login(db, email, password=PW):
    return ApiRouter(db, AuthService(db)).handle_request(
        "POST", "/api/auth/login", {}, {"email": email, "password": password})


def test_all_nine_accounts_log_in_on_a_fresh_database(db):
    assert len(DEMO_ACCOUNTS) == 9
    assert ensure_demo_accounts(db, PW) == 9
    for account in DEMO_ACCOUNTS:
        code, data = _login(db, account["email"])
        assert code == 200, (account["email"], data)
        assert data["user"]["role"] == account["role"]


def test_links_match_the_handed_out_sheet(db):
    ensure_demo_accounts(db, PW)
    active = {(r["patient_id"], r["caregiver_id"]) for r in db.fetchall(
        "SELECT patient_id, caregiver_id FROM patient_caregivers WHERE is_active=1")}
    assert active == {("patient_001", "caregiver_001"), ("patient_002", "caregiver_002")}
    expired = db.fetchone("SELECT is_active FROM patient_caregivers WHERE caregiver_id='caregiver_003'")
    assert expired["is_active"] == 0
    team = {(r["patient_id"], r["clinician_id"]) for r in db.fetchall(
        "SELECT patient_id, clinician_id FROM care_team WHERE is_active=1")}
    assert {("patient_001", "clinician_001"), ("patient_002", "clinician_001"),
            ("patient_001", "clinician_003"), ("patient_002", "clinician_003")} <= team


def test_rerun_is_idempotent_and_restores_a_changed_password(db):
    ensure_demo_accounts(db, PW)
    db.execute("UPDATE users SET password_hash='!' WHERE email='tuan.caregiver@example.com'")
    ensure_demo_accounts(db, PW)
    assert _login(db, "tuan.caregiver@example.com")[0] == 200
    assert db.fetchone("SELECT COUNT(*) AS n FROM users WHERE email='tuan.caregiver@example.com'")["n"] == 1


def test_admin_can_view_the_demo_password(db):
    from shared.services.password_vault import reveal

    ensure_demo_accounts(db, PW)
    assert reveal(db, "user_doc_001").get("password") == PW


@pytest.mark.parametrize("password", ["", "short-pw", "demo"])
def test_missing_or_weak_password_creates_nothing(db, password):
    assert ensure_demo_accounts(db, password) == 0
    assert _login(db, "tuan.caregiver@example.com", password or "x")[0] != 200
