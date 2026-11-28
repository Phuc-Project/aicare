"""Package genuine AI-processed recordings as the three AICare evidence clips.

First load each real source clip in the desktop app using 📹 Nguồn Camera, then
record the processed preview with 🔴 Quay Video Minh Chứng. Pass those resulting
MP4 files here to copy them to stable, clearly named paths. This script never
fabricates footage, AI detections, medication confirmations, or fall alerts.

Safety: stage fall exercises onto a bed or padded chair with a caregiver beside
the participant; never ask an older adult to fall onto a hard floor. Use a
clearly labeled prop for medication demonstrations unless their clinician has
approved a real dose at that time. Stop if the participant feels unwell.

Example:
  python scripts/record_elderly_evidence_videos.py --fall fall_processed.mp4 \\
      --medication medication_processed.mp4 --exercise exercise_processed.mp4
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.config import DATA_DIR


OUTPUTS = {
    "fall": "01_minh_chung_phat_hien_nga.mp4",
    "medication": "02_minh_chung_uong_thuoc.mp4",
    "exercise": "03_minh_chung_tap_the_duc.mp4",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fall", type=Path, help="Video MP4 đã xử lý AI cho tình huống mất thăng bằng/ngã an toàn")
    parser.add_argument("--medication", type=Path, help="Video MP4 đã xử lý AI cho tình huống uống thuốc")
    parser.add_argument("--exercise", type=Path, help="Video MP4 đã xử lý AI cho bài tập thể dục")
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR / "evidence_videos")
    args = parser.parse_args()

    sources = {key: getattr(args, key) for key in OUTPUTS if getattr(args, key) is not None}
    if not sources:
        parser.print_help()
        return 0

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for scenario, source in sources.items():
        if not source.is_file() or source.suffix.lower() != ".mp4":
            parser.error(f"Tệp nguồn phải tồn tại và có đuôi .mp4: {source}")
        destination = args.output_dir / OUTPUTS[scenario]
        if source.resolve() == destination.resolve():
            continue
        shutil.copy2(source, destination)
        print(f"Đã đóng gói video nguồn: {destination}")
    print("Chỉ video đã quay từ người thật và luồng AI thực tế mới là minh chứng; hãy xem lại từng tệp trước khi chia sẻ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
