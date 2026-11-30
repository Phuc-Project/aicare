"""Admin-viewable copy of account passwords (customer request 30/11: "quản trị viên xem được mật khẩu").

Login still checks the one-way PBKDF2 hash in ``users.password_hash``. Next to it, this module keeps the
password encrypted with Fernet (AES-128-CBC + HMAC) so that the administrator, and only the administrator,
can reveal it in the admin portal. Every reveal is written to the audit log.

A copy is stored whenever the server sees the plain password: account creation, admin reset, the
bootstrap/env accounts and every successful login. The stored hash is kept alongside, so a password that
was later changed somewhere else (desktop app, script) is reported as "đã đổi" instead of showing an old
value.

Key: ``AICARE_PASSWORD_VAULT_KEY`` (a Fernet key) if set, otherwise a key file created next to the
database (``.password_vault.key``). Losing the key only loses the viewable copies, never the logins.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("PasswordVault")

_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS password_vault (
    user_id TEXT PRIMARY KEY,
    ciphertext TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def _key_file(db) -> Path:
    db_path = getattr(db, "db_path", "") or ""
    if db_path and db_path != ":memory:":
        return Path(db_path).resolve().parent / ".password_vault.key"
    from shared.config import DATA_DIR

    return Path(DATA_DIR) / ".password_vault.key"


def _fernet(db):
    from cryptography.fernet import Fernet

    env_key = (os.getenv("AICARE_PASSWORD_VAULT_KEY") or "").strip()
    if env_key:
        return Fernet(env_key.encode("ascii"))
    path = _key_file(db)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Fernet.generate_key())
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return Fernet(path.read_bytes().strip())


def _ensure_table(conn) -> None:
    conn.execute(_TABLE_SQL)


def remember(db, user_id: str, password: str, verify: bool = True) -> None:
    """Store an encrypted copy of ``password`` for ``user_id``. Never raises: logins must not depend on it.

    ``verify`` checks the password against the stored hash first, so a password that was typed but not
    applied (e.g. desktop registration with an existing caregiver email) is never shown as current.
    Login passes ``verify=False`` because it has just verified it."""
    if not user_id or not isinstance(password, str) or not password:
        return
    try:
        token = _fernet(db).encrypt(password.encode("utf-8")).decode("ascii")
        with db.connect() as conn:
            _ensure_table(conn)
            row = conn.fetchone("SELECT password_hash FROM users WHERE user_id=?", (user_id,))
            if not row or not row.get("password_hash"):
                return
            if verify:
                from shared.services.credential_security import verify_password

                if not verify_password(password, row["password_hash"]):
                    return
            conn.execute(
                "INSERT INTO password_vault(user_id, ciphertext, password_hash, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET ciphertext=excluded.ciphertext, "
                "password_hash=excluded.password_hash, updated_at=excluded.updated_at",
                (user_id, token, row["password_hash"], datetime.now(timezone.utc).isoformat()),
            )
    except Exception as exc:  # pragma: no cover - defensive: vault problems never block an account action
        log.warning("Could not store the admin copy of a password (%s)", type(exc).__name__)


def reveal(db, user_id: str) -> dict:
    """Return ``{"status": "ok", "password": ...}`` or a status explaining why no copy is available."""
    with db.connect() as conn:
        _ensure_table(conn)
        user = conn.fetchone("SELECT password_hash FROM users WHERE user_id=?", (user_id,))
        if not user:
            return {"status": "not_found"}
        row = conn.fetchone("SELECT ciphertext, password_hash, updated_at FROM password_vault WHERE user_id=?", (user_id,))
    if (user.get("password_hash") or "") in ("", "!"):
        return {"status": "disabled"}
    if not row:
        return {"status": "unknown"}
    if row["password_hash"] != user["password_hash"]:
        return {"status": "changed", "updated_at": row["updated_at"]}
    try:
        password = _fernet(db).decrypt(row["ciphertext"].encode("ascii")).decode("utf-8")
    except Exception:
        return {"status": "key_mismatch"}
    return {"status": "ok", "password": password, "updated_at": row["updated_at"]}


def statuses(db) -> dict[str, str]:
    """user_id -> ok | changed | unknown, for the account table (no plaintext)."""
    with db.connect() as conn:
        _ensure_table(conn)
        rows = conn.fetchall(
            "SELECT u.user_id, u.password_hash AS current, v.password_hash AS stored FROM users u "
            "LEFT JOIN password_vault v ON v.user_id=u.user_id"
        )
    result = {}
    for r in rows:
        if (r["current"] or "") in ("", "!"):
            result[r["user_id"]] = "disabled"
        elif r["stored"] is None:
            result[r["user_id"]] = "unknown"
        else:
            result[r["user_id"]] = "ok" if r["stored"] == r["current"] else "changed"
    return result
