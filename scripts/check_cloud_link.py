"""Check the link between the home app (this computer) and the web server on Render.

    python scripts/check_cloud_link.py

Read-only: it calls GET /api/health and GET /api/device/patients/<id>/snapshot, nothing is written.
Conditions for the two machines to talk (see README, "Nối app tại nhà với web trên Render"):
  1. .env of the home app has AICARE_CLOUD_URL and AICARE_DEVICE_KEY (key >= 16 characters).
  2. The server's AICARE_DEVICE_KEYS contains that same key, bound to the patient id (or "*").
  3. That patient id exists on the server (AICARE_CLOUD_PATIENT_ID, default: the app's patient).
  4. The home computer reaches the server over HTTPS (Internet, no proxy/firewall block).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

COLD_START_TIMEOUT_S = 90  # a sleeping Render Free service needs ~50 s to wake up


def _say(ok: bool | None, text: str) -> None:
    mark = {True: "[OK]  ", False: "[LỖI] ", None: "[--]  "}[ok]
    print(mark + text)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import shared.config as config
    from shared.ai_runtime.cloud_device import cloud_settings

    print(f"Tệp cấu hình đang đọc: {config.env_file} ({'có' if Path(config.env_file).exists() else 'CHƯA CÓ'})")
    settings = cloud_settings()
    if not settings:
        _say(False, "Chưa đặt AICARE_CLOUD_URL hoặc AICARE_DEVICE_KEY (khoá >= 16 ký tự).")
        print("      App đang chạy riêng trên máy này, không nối với web. Thêm vào tệp .env ở trên:")
        print("        AICARE_CLOUD_URL=https://<tên-service>.onrender.com")
        print("        AICARE_DEVICE_KEY=<khoá trùng với AICARE_DEVICE_KEYS trên Render>")
        print("        AICARE_CLOUD_PATIENT_ID=<mã bệnh nhân trên web, ví dụ patient_001>")
        return 1
    url, key = settings
    pid = os.getenv("AICARE_CLOUD_PATIENT_ID") or getattr(config, "DEFAULT_PATIENT_ID", None)
    _say(True, f"Máy chủ: {url} · bệnh nhân: {pid}")
    if not url.startswith("https://") and "localhost" not in url and "127.0.0.1" not in url:
        _say(None, "Địa chỉ không phải https://; Render chỉ nhận https.")

    import requests

    try:
        r = requests.get(url + "/api/health", timeout=COLD_START_TIMEOUT_S)
        _say(r.ok, f"Máy chủ phản hồi /api/health: mã {r.status_code}")
        if not r.ok:
            return 1
    except requests.RequestException as exc:
        _say(False, f"Không tới được máy chủ: {type(exc).__name__}. Kiểm tra Internet, địa chỉ URL, "
                    "tường lửa/proxy, và service trên Render đang chạy.")
        return 1

    try:
        r = requests.get(f"{url}/api/device/patients/{pid}/snapshot", headers={"X-Device-Key": key},
                         timeout=COLD_START_TIMEOUT_S)
    except requests.RequestException as exc:
        _say(False, f"Lỗi mạng khi xác thực thiết bị: {type(exc).__name__}")
        return 1
    if r.status_code == 200:
        _say(True, "Khoá thiết bị hợp lệ và bệnh nhân có trên máy chủ. Hai máy đã nối được.")
        return 0
    if r.status_code == 401:
        _say(False, "Sai khoá: AICARE_DEVICE_KEY không khớp AICARE_DEVICE_KEYS trên Render, "
                    f"hoặc khoá đó không được gán cho bệnh nhân {pid} (dạng khoá:{pid} hoặc khoá:*).")
    elif r.status_code == 404:
        _say(False, f"Máy chủ chưa có bệnh nhân {pid}. Tạo hồ sơ trên web (hoặc AICARE_BOOTSTRAP_CAREGIVER) "
                    "rồi đặt AICARE_CLOUD_PATIENT_ID cho đúng. Gói Free mất dữ liệu khi Render khởi động lại.")
    else:
        _say(False, f"Máy chủ trả mã {r.status_code}.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
