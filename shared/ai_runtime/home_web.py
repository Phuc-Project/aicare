"""Browser "home device" (templates/home_device.html): a phone or laptop runs MediaPipe in the page and
uses these session-authenticated routes instead of the desktop app's X-Device-Key routes.

Mounted under /api/patients/{id}/ai/ by web_routes.handle_ai_route (patient access already checked):

    POST device/observations   {"observations": [...]}   same schema as /api/device/.../observations
    POST device/holistic       {"frames": [...]}         same schema as /api/device/.../holistic
    GET  device/commands?after=N                           lines to speak + medication-window flag
    POST home/voice            {"text": "..."}             reply for the elder (clock, falls check-in,
                                                           objects, medication, call doctor/family)

The server brain decides exactly as for the desktop cloud device: posture timers, falls, intake.
Only landmarks reach the server, never video. Clinicians can read but cannot act as the home device.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError

log = logging.getLogger("HomeWeb")
DEVICE_ROLES = ("caregiver", "patient", "admin")
VOICE_PER_MINUTE = 12          # per user; the page sends one request per spoken sentence
REPEAT_WINDOW_S = 180          # the same call ("gọi bác sĩ") within 3 minutes reuses the open request
_voice_hits: dict[str, list[float]] = {}
_voice_lock = threading.Lock()


def _voice_rate_ok(user_id: str) -> bool:
    import time

    now = time.monotonic()
    with _voice_lock:
        hits = [t for t in _voice_hits.get(user_id, []) if now - t < 60]
        if len(hits) >= VOICE_PER_MINUTE:
            _voice_hits[user_id] = hits
            return False
        _voice_hits[user_id] = hits + [now]
        return True


def _role(db, user_id: str) -> str | None:
    row = db.fetchone("SELECT role FROM users WHERE user_id=? AND is_active=1", (user_id,))
    return row["role"] if row else None


def handle_home_route(db, auth, method, rest, query, body, patient_id, user_id):
    from shared.ai_runtime.device_api import Batch, get_service

    body = body or {}
    if _role(db, user_id) not in DEVICE_ROLES:
        return 403, {"error": "Chỉ người nhà hoặc thiết bị tại nhà mới dùng được chế độ này"}
    if method == "POST" and rest[0] == "device":
        # Device data drives fall/intake decisions: view-only links must not be able to feed it.
        allowed, err = auth.check_patient_access(user_id, patient_id, "edit_schedule")
        if not allowed:
            return 403, {"error": err or "Không có quyền gửi dữ liệu thiết bị cho hồ sơ này"}
    service = get_service(db)
    try:
        if method == "POST" and rest == ["device", "observations"]:
            return 200, service.ingest(patient_id, Batch(observations=body.get("observations", [])))
        if method == "POST" and rest == ["device", "holistic"]:
            return 200, service.ingest(patient_id, Batch(frames=body.get("frames", [])))
        if method == "GET" and rest == ["device", "commands"]:
            raw = query.get("after", "0")
            raw = raw[0] if isinstance(raw, list) else raw
            return 200, service.commands(patient_id, int(raw or 0))
        if method == "POST" and rest == ["home", "voice"]:
            text = str(body.get("text") or "").strip()[:300]
            if not text:
                return 400, {"error": "Chưa có câu nói"}
            if not _voice_rate_ok(user_id):
                return 429, {"error": "Bác nói hơi nhanh, chờ một chút rồi nói lại nhé."}
            return 200, home_voice(db, service, patient_id, text, confirmed=bool(body.get("confirm")))
    except ValidationError as exc:
        return 422, {"error": "Dữ liệu không hợp lệ", "detail": exc.errors(include_url=False, include_context=False)[:5]}
    except ValueError:
        return 400, {"error": "Tham số không hợp lệ"}
    return 404, {"error": "Endpoint không tồn tại"}


# ------------------------------------------------------------------ voice


def _patient(db, pid):
    return db.fetchone("SELECT full_name, timezone FROM patients WHERE patient_id=?", (pid,)) or {}


def _today_doses(db, pid, tz_name):
    from zoneinfo import ZoneInfo

    try:
        today = datetime.now(ZoneInfo(tz_name or "Asia/Ho_Chi_Minh")).date().isoformat()
    except Exception:
        today = datetime.now(timezone.utc).date().isoformat()
    return db.fetchall(
        "SELECT occurrence_id, medication_name_snapshot, dose_snapshot, local_scheduled_time, scheduled_at_utc, state "
        "FROM dose_occurrences WHERE patient_id=? AND local_scheduled_time LIKE ? AND state!='CANCELLED' "
        "ORDER BY local_scheduled_time",
        (pid, f"{today}%"),
    )


def _current_dose(doses):
    """The dose the elder most likely means: not yet confirmed, due from 3 h ago to 1 h ahead, closest first."""
    now = datetime.now(timezone.utc)
    best = None
    for d in doses:
        if d["state"] == "CONFIRMED":
            continue
        try:
            at = datetime.fromisoformat(d["scheduled_at_utc"])
        except (TypeError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        gap = abs((now - at).total_seconds())
        if now - timedelta(hours=3) <= at <= now + timedelta(hours=1) and (best is None or gap < best[0]):
            best = (gap, d)
    return best[1] if best else None


def home_voice(db, service, pid: str, text: str, confirmed: bool = False) -> dict:
    from features.voice_assistant.clock_answers import answer as clock_answer
    from features.voice_assistant.local_rules.engine import IntentEngine

    patient = _patient(db, pid)
    tz_name = patient.get("timezone") or "Asia/Ho_Chi_Minh"
    reply = clock_answer(text, tz=tz_name)
    if reply:
        return {"reply": reply}
    reply = service.voice(pid, text)  # fall check-in ("tôi ổn" / "cứu"), "kính của tôi đâu"
    if reply:
        return {"reply": reply}

    doses = _today_doses(db, pid, tz_name)
    current = _current_dose(doses)
    utterance_id = uuid.uuid4().hex
    ctx = {"patient_id": pid, "session_id": utterance_id}
    # Without a due dose the rules would only ask "which dose?"; a placeholder lets us answer plainly.
    ctx["medication_occurrence_id"] = current["occurrence_id"] if current else "none_due"

    parsed = IntentEngine().parse(text, ctx, utterance_id)
    intents = [a["intent"] for a in parsed["actions"]]

    if "medication_taken" in intents:
        if not current:
            return {"reply": "Hiện chưa có lượt thuốc nào đang chờ uống, bác ạ."}
        return {"action": "confirm_dose", "dose": current,
                "reply": f"Bác xác nhận đã uống {current['medication_name_snapshot']} nhé?"}
    if "medication_schedule" in intents or "medication_question" in intents:
        pending = [d for d in doses if d["state"] != "CONFIRMED"]
        if not pending:
            return {"reply": "Hôm nay bác đã uống đủ thuốc rồi ạ." if doses else "Hôm nay bác không có lịch uống thuốc."}
        items = ", ".join(f"{d['local_scheduled_time'][11:16]} {d['medication_name_snapshot']}" for d in pending[:4])
        return {"reply": f"Thuốc còn lại hôm nay: {items}."}

    notify = [a for a in parsed["actions"] if a["roles"]]
    if notify:
        urgent = any(a["intent"] == "urgent_help" for a in notify)
        if not urgent and not confirmed and any(a.get("needs_confirmation") for a in notify):
            # Same rule as the desktop: a misheard "gọi bác sĩ" must not page anyone before the elder agrees.
            who = " và ".join(dict.fromkeys({"doctor": "bác sĩ", "caregiver": "người nhà"}[r]
                                              for a in notify for r in a["roles"]))
            return {"action": "confirm_request", "text": text, "reply": f"Bác muốn cháu báo cho {who} phải không ạ?"}
        return _send_requests(db, pid, parsed, notify)
    if parsed.get("clarification"):
        return {"reply": parsed["clarification"]}
    return {"reply": "Cháu chưa hiểu ý bác. Bác có thể nói: mấy giờ rồi, tôi đã uống thuốc rồi, gọi bác sĩ, gọi con, cứu tôi với."}


def _send_requests(db, pid, parsed, actions) -> dict:
    from features.voice_assistant.local_rules.requests import RequestService

    requests_ = RequestService(db)
    created, names, problems = [], [], []
    since = (datetime.now(timezone.utc) - timedelta(seconds=REPEAT_WINDOW_S)).isoformat()
    for action in actions:
        recent = db.fetchone("SELECT request_id FROM voice_requests WHERE patient_id=? AND intent=? AND status='open' "
                             "AND created_at>=? ORDER BY created_at DESC LIMIT 1", (pid, action["intent"], since))
        if recent:  # repeated or replayed call: no second round of emails
            return {"reply": "Cháu đã báo rồi, mọi người đang được thông báo. Bác chờ một chút nhé.",
                    "requests": [recent["request_id"]]}
        try:
            recipients = requests_.resolve(pid, action["roles"])
            created.append(requests_.create(parsed, action, recipients))
            names.extend(r["full_name"] or r["email"] for r in recipients)
        except ValueError as exc:
            problems.append(str(exc))
    if created:
        threading.Thread(target=_deliver, args=(db, created), name="HomeVoiceDelivery", daemon=True).start()
        who = ", ".join(dict.fromkeys(names))
        urgent = any(a["intent"] == "urgent_help" for a in actions)
        reply = (f"Cháu đã báo khẩn cho {who}. Bác cố gắng giữ bình tĩnh nhé." if urgent
                 else f"Cháu đã gửi lời nhắn tới {who}.")
        return {"reply": reply, "requests": created}
    return {"reply": problems[0] if problems else "Chưa gửi được yêu cầu, bác hãy gọi điện trực tiếp nhé."}


def _deliver(db, request_ids) -> None:
    try:
        from features.voice_assistant.local_rules.requests import RequestService
        from shared.services.email_service import EmailService

        service = RequestService(db, EmailService(mode="medication"))
        for rid in request_ids:
            service.deliver(online=True, request_id=rid)
    except Exception as exc:  # email is best effort; the request is already visible in the portal
        log.warning("Voice request email delivery failed: %s", type(exc).__name__)
