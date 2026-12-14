"""The 9 demo accounts handed to customers (sheet "Tai_khoan_AI_Care_local.xlsx").

Migration 013 removes the shipped sample logins, and Render Free wipes its SQLite database on every
wake-up, so on a fresh server only the administrator remains. When ``AICARE_DEMO_PASSWORD`` is set,
the server recreates these accounts, their family/doctor links and one shared password at every boot,
so each account logs in at the first try. Leave the variable unset on a real deployment.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

log = logging.getLogger(__name__)

MIN_PASSWORD_LEN = 12
FOREVER = ("2024-01-01T00:00:00+00:00", "2099-12-31T23:59:59+00:00")
EXPIRED = ("2023-01-01T00:00:00+00:00", "2025-01-01T00:00:00+00:00")

DEMO_ACCOUNTS = (
    {"user_id": "user_admin_001", "email": "admin@unifiedcare.local", "phone": "0900000000",
     "full_name": "Quản trị viên", "role": "admin"},
    {"user_id": "user_pat_001", "email": "hoanganh.patient@example.com", "phone": "0901111222",
     "full_name": "Cụ Hoàng Anh", "role": "patient"},
    {"user_id": "user_pat_002", "email": "maihuong.patient@example.com", "phone": "0902222333",
     "full_name": "Cụ Mai Hương", "role": "patient"},
    {"user_id": "user_care_001", "email": "tuan.caregiver@example.com", "phone": "0913333444",
     "full_name": "Nguyễn Văn Tuấn", "role": "caregiver"},
    {"user_id": "user_care_002", "email": "lan.caregiver@example.com", "phone": "0914444555",
     "full_name": "Lê Thị Lan", "role": "caregiver"},
    {"user_id": "user_care_003", "email": "binh.old@example.com", "phone": "0915555666",
     "full_name": "Trần Văn Bình", "role": "caregiver"},
    {"user_id": "user_doc_001", "email": "dr.an@laokhoa.example.com", "phone": "0988888999",
     "full_name": "BS Nguyễn Văn An", "role": "clinician"},
    {"user_id": "user_doc_002", "email": "contact-4bcc03e4@example.com", "phone": "0977666555",
     "full_name": "BS Phạm Mai", "role": "clinician"},
    {"user_id": "user_doc_003", "email": "dr.cuong@laokhoa.example.com", "phone": "0989998877",
     "full_name": "BS Lê Văn Cường", "role": "clinician"},
)

# caregiver_id, user_id, relationship
CAREGIVERS = (
    ("caregiver_001", "user_care_001", "Con trai"),
    ("caregiver_002", "user_care_002", "Con gái"),
    ("caregiver_003", "user_care_003", "Người chăm sóc cũ"),
)
# id, patient, caregiver, relationship, primary, priority, edit schedule, view health, validity, active
PATIENT_CAREGIVERS = (
    ("pc_001", "patient_001", "caregiver_001", "Con trai", 1, 1, 1, 1, FOREVER, 1),
    ("pc_002", "patient_002", "caregiver_002", "Con gái", 1, 1, 1, 1, FOREVER, 1),
    ("pc_003", "patient_001", "caregiver_003", "Người chăm sóc cũ", 0, 2, 0, 0, EXPIRED, 0),
)
# clinician_id, user_id, workplace, specialty, licence
CLINICIANS = (
    ("clinician_001", "user_doc_001", "Bệnh viện Lão khoa Trung Ương", "Lão khoa & Tim mạch", "CCHN-0012984"),
    ("clinician_002", "user_doc_002", "Bệnh viện Bạch Mai", "Nội tiết & Chuyển hóa", "CCHN-004567-BYT"),
    ("clinician_003", "user_doc_003", "Bệnh viện Lão khoa Trung Ương", "Khoa Nội Tim Mạch", "CCHN-009988-BYT"),
)
# id, patient, clinician, role, validity, consent, active
CARE_TEAM = (
    ("ct_001", "patient_001", "clinician_001", "Bác sĩ phụ trách tim mạch", FOREVER, "GRANTED", 1),
    ("ct_002", "patient_002", "clinician_001", "Bác sĩ theo dõi đường huyết", FOREVER, "GRANTED", 1),
    ("ct_003", "patient_001", "clinician_002", "Bác sĩ tư vấn cũ", EXPIRED, "REVOKED", 0),
    ("ct_004", "patient_001", "clinician_003", "Bác sĩ phụ trách ca trực", FOREVER, "GRANTED", 1),
    ("ct_005", "patient_002", "clinician_003", "Bác sĩ phụ trách ca trực", FOREVER, "GRANTED", 1),
)


def _valid_password(password) -> bool:
    from shared.services.credential_security import LEGACY_DEFAULTS

    return isinstance(password, str) and len(password) >= MIN_PASSWORD_LEN and password not in LEGACY_DEFAULTS


def _patients_present(conn) -> bool:
    rows = conn.fetchall("SELECT patient_id FROM patients WHERE patient_id IN ('patient_001','patient_002')")
    return len(rows) == 2


def _upsert_users(conn, password_hash_for, now: str) -> None:
    for a in DEMO_ACCOUNTS:
        row = conn.fetchone("SELECT user_id FROM users WHERE user_id=? OR LOWER(email)=?", (a["user_id"], a["email"]))
        if row and row["user_id"] != a["user_id"]:
            log.warning("Demo account %s skipped: the email belongs to another user", a["email"])
            continue
        if not row:
            conn.execute(
                "INSERT INTO users (user_id, email, phone, full_name, password_hash, role, is_active, created_at) "
                "VALUES (?,?,?,?,'!',?,1,?)",
                (a["user_id"], a["email"], a["phone"], a["full_name"], a["role"], now))
        new_hash = password_hash_for(a["user_id"])
        if new_hash:
            conn.execute("UPDATE users SET password_hash=?, is_active=1 WHERE user_id=?", (new_hash, a["user_id"]))
        else:
            conn.execute("UPDATE users SET is_active=1 WHERE user_id=?", (a["user_id"],))


def _upsert_links(conn) -> None:
    for cid, uid, desc in CAREGIVERS:
        conn.execute("INSERT OR IGNORE INTO caregivers (caregiver_id, user_id, email_verified, phone_verified, "
                     "relationship_desc) VALUES (?,?,1,1,?)", (cid, uid, desc))
    for pid, patient, cid, rel, primary, prio, edit, view, (start, end), active in PATIENT_CAREGIVERS:
        conn.execute(
            "INSERT OR IGNORE INTO patient_caregivers (patient_caregiver_id, patient_id, caregiver_id, "
            "relationship_type, is_primary, notification_priority, can_edit_schedule, can_view_health, "
            "consent_status, valid_from, valid_to, is_active) VALUES (?,?,?,?,?,?,?,?,'GRANTED',?,?,?)",
            (pid, patient, cid, rel, primary, prio, edit, view, start, end, active))
    for cid, uid, workplace, specialty, licence in CLINICIANS:
        conn.execute("INSERT OR IGNORE INTO clinicians (clinician_id, user_id, workplace, specialty, "
                     "license_number, is_verified) VALUES (?,?,?,?,?,1)", (cid, uid, workplace, specialty, licence))
    for tid, patient, cid, role, (start, end), consent, active in CARE_TEAM:
        conn.execute(
            "INSERT OR IGNORE INTO care_team (care_team_id, patient_id, clinician_id, role_description, "
            "valid_from, valid_to, consent_status, is_active) VALUES (?,?,?,?,?,?,?,?)",
            (tid, patient, cid, role, start, end, consent, active))


def ensure_demo_accounts(db, password: str) -> int:
    """Create or repair the 9 demo accounts with ``password``. Returns how many accounts are ready (0 = off)."""
    if not _valid_password(password):
        if password:
            log.error("AICARE_DEMO_PASSWORD must have at least %d characters; demo accounts not created",
                      MIN_PASSWORD_LEN)
        return 0
    from shared.services.credential_security import hash_password, verify_password

    current = {r["user_id"]: r["password_hash"] for r in db.fetchall(
        "SELECT user_id, password_hash FROM users WHERE user_id IN (%s)" % ",".join("?" * len(DEMO_ACCOUNTS)),
        tuple(a["user_id"] for a in DEMO_ACCOUNTS))}

    def password_hash_for(user_id):
        stored = current.get(user_id) or ""
        if stored not in ("", "!") and verify_password(password, stored):
            return None  # already right: keep the hash (and the admin's stored copy) unchanged
        return hash_password(password)

    with db.connect() as conn:
        if not _patients_present(conn):
            log.error("Demo accounts not created: patient_001 / patient_002 are missing")
            return 0
        _upsert_users(conn, password_hash_for, datetime.now(timezone.utc).isoformat())
        _upsert_links(conn)

    from shared.services.password_vault import remember

    ready = 0
    for a in DEMO_ACCOUNTS:
        row = db.fetchone("SELECT password_hash FROM users WHERE user_id=?", (a["user_id"],))
        if row and verify_password(password, row["password_hash"]):
            remember(db, a["user_id"], password, verify=False)
            ready += 1
    log.info("Demo accounts ready: %d/%d (AICARE_DEMO_PASSWORD)", ready, len(DEMO_ACCOUNTS))
    return ready
