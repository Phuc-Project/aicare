"""
Central Camera Manager for AI Rehabilitation Assistant.
Provides a unified, thread-safe camera capture engine to prevent multiple
modules from independently opening or contesting the hardware camera device.
"""

from __future__ import annotations

import logging
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit

import cv2
import numpy as np

# Qt imports for seamless GUI integration
try:
    from PyQt5.QtCore import QObject, QThread, pyqtSignal
    from PyQt5.QtGui import QImage
    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False
    QThread = object
    pyqtSignal = lambda *args: None

from shared.config import CAMERA_INDEX, FRAME_HEIGHT, FRAME_WIDTH, SHARED_DATA_DIR

logger = logging.getLogger("CameraManager")


class CameraManager(QThread if QT_AVAILABLE else object):
    """
    Singleton Camera Capture and Distribution Engine.
    Guarantees that only ONE VideoCapture object exists across the entire system.
    """
    if QT_AVAILABLE:
        frame_ready = pyqtSignal(object)  # Emits QImage or np.ndarray
        raw_frame_ready = pyqtSignal(np.ndarray)

    _instance: Optional[CameraManager] = None
    _lock = threading.Lock()

    MODE_MONITOR = "monitor"
    MODE_REHABILITATION = "rehabilitation"

    def __init__(self, camera_index: int = CAMERA_INDEX) -> None:
        if QT_AVAILABLE:
            super().__init__()
        self.camera_index = camera_index
        self.camera_source: int | str = self._load_saved_source(camera_index)
        self._source_lock = threading.Lock()
        self._requested_source: int | str | None = None
        self._retry_after = 0.0
        self._running = False
        self._paused = False
        self._cap: Optional[cv2.VideoCapture] = None
        self._latest_raw_frame: Optional[np.ndarray] = None
        self._latest_annotated_frame: Optional[np.ndarray] = None
        self._frame_lock = threading.Lock()
        self._fps: float = 30.0
        self._sim_tick: int = 0
        self._is_hardware_available = False
        self.latest_capture_valid = False
        self.latest_capture_pts = None
        self._mode = self.MODE_MONITOR
        self._frame_processors: List[Callable[[np.ndarray], np.ndarray]] = []

    @classmethod
    def get_instance(cls, camera_index: int = CAMERA_INDEX) -> CameraManager:
        """Thread-safe Singleton accessor."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = CameraManager(camera_index=camera_index)
            return cls._instance

    @staticmethod
    def _source_settings_path() -> Path:
        return SHARED_DATA_DIR / "camera_settings.json"

    @staticmethod
    def _source_description(source: int | str) -> str:
        if isinstance(source, int):
            return f"camera index {source}"
        if Path(source).is_file():
            return "video file"
        scheme = urlsplit(source).scheme.lower()
        return "network stream" if scheme in ("rtsp", "http", "https", "mjpeg") else "camera source"

    @classmethod
    def _load_saved_source(cls, default: int) -> int | str:
        try:
            value = json.loads(cls._source_settings_path().read_text(encoding="utf-8")).get("source", default)
            return value if isinstance(value, (int, str)) else default
        except Exception:
            return default

    @staticmethod
    def list_available_cameras(max_index: int = 6) -> list[int]:
        """Return local camera indices that can produce a frame."""
        found = []
        for index in range(max(0, int(max_index)) + 1):
            cap = None
            try:
                cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(index)
                if cap.isOpened():
                    ok, frame = cap.read()
                    if ok and frame is not None and frame.size:
                        found.append(index)
            except Exception:
                pass
            finally:
                if cap is not None:
                    cap.release()
        return found

    def switch_camera_source(self, source: int | str) -> bool:
        """Queue a local, network, or video-file source switch on the capture thread."""
        if not isinstance(source, (int, str)) or (isinstance(source, str) and not source.strip()):
            return False
        source = source if isinstance(source, int) else source.strip()
        try:
            persist = True
            if isinstance(source, str):
                parsed = urlsplit(source)
                persist = not (parsed.scheme.lower() in ("rtsp", "http", "https") and parsed.username is not None)
            if persist:
                self._source_settings_path().parent.mkdir(parents=True, exist_ok=True)
                self._source_settings_path().write_text(json.dumps({"source": source}, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                logger.info("Network camera credentials are kept for this session only")
        except Exception as exc:
            logger.warning("Could not persist camera source: %s", exc)
        with self._source_lock:
            self._requested_source = source
        if not self._running:
            self.camera_source = source
            self.camera_index = source if isinstance(source, int) else -1
        return True

    def _open_source(self, source: int | str):
        try:
            if isinstance(source, int):
                cap = cv2.VideoCapture(source, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(source)
            else:
                cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if cap.isOpened():
                self._cap = cap
                if isinstance(source, str) and Path(source).is_file():
                    source_fps = cap.get(cv2.CAP_PROP_FPS)
                    self._fps = max(1.0, min(60.0, source_fps if source_fps and source_fps > 0 else 25.0))
                else:
                    self._fps = 30.0
                self._is_hardware_available = True
                logger.info("Opened %s", self._source_description(source))
                return True
            cap.release()
        except Exception as exc:
            logger.warning("Could not open %s (%s)", self._source_description(source), type(exc).__name__)
        self._cap = None
        self._is_hardware_available = False
        return False

    def set_mode(self, mode: str) -> None:
        """Switch active operational mode ('monitor' or 'rehabilitation')."""
        self._mode = mode
        logger.info("CameraManager switched mode to: %s", mode)

    def get_mode(self) -> str:
        return self._mode

    def is_hardware_camera(self) -> bool:
        """Returns True if a real physical camera is open."""
        return self._is_hardware_available

    def register_processor(self, processor_fn: Callable[[np.ndarray], np.ndarray]) -> None:
        """Register an active frame processing filter/annotator."""
        if processor_fn not in self._frame_processors:
            self._frame_processors.append(processor_fn)

    def unregister_processor(self, processor_fn: Callable[[np.ndarray], np.ndarray]) -> None:
        """Remove a previously registered frame processor."""
        if processor_fn in self._frame_processors:
            self._frame_processors.remove(processor_fn)

    def start_camera(self) -> bool:
        """Initialize camera capture and begin background thread."""
        if self._running:
            return True
        if QT_AVAILABLE and self.isRunning():
            logger.warning("Capture thread is still stopping; restart deferred")
            return False

        self._running = True
        if QT_AVAILABLE and isinstance(self, QThread):
            self.start()
        else:
            self._worker_thread = threading.Thread(target=self.run, daemon=True)
            self._worker_thread.start()
        return True

    def stop_camera(self) -> None:
        """Safely release camera hardware and terminate capture thread."""
        self._running = False
        if QT_AVAILABLE and self.isRunning() and QThread.currentThread() != self:
            if not self.wait(3000):
                logger.warning("Capture stop timed out; hardware stays owned by capture thread")
                return
        elif not QT_AVAILABLE and hasattr(self, "_worker_thread") and self._worker_thread is not threading.current_thread():
            self._worker_thread.join(timeout=3.)
            if self._worker_thread.is_alive():
                return
        if self._cap is not None:
            try:
                self._cap.release()
                logger.info("Released camera capture hardware.")
            except Exception as e:
                logger.error("Error releasing camera: %s", e)
            self._cap = None
        self._is_hardware_available = False
        with self._frame_lock:
            self.latest_capture_valid = False

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def get_latest_frame(self) -> Optional[np.ndarray]:
        """Thread-safe getter for latest raw video frame."""
        with self._frame_lock:
            if self._latest_raw_frame is not None:
                return self._latest_raw_frame.copy()
            return None

    def get_capture_packet(self):
        """Return image, monotonic capture time and validity from the same capture."""
        with self._frame_lock:
            frame = self._latest_raw_frame.copy() if self._latest_raw_frame is not None else None
            return frame, self.latest_capture_pts, self.latest_capture_valid

    def _generate_simulated_frame(self) -> np.ndarray:
        """Generate high-contrast simulated test frame with dynamic animations."""
        self._sim_tick += 1
        frame = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)

        # Subtle dark gradient background
        for y in range(FRAME_HEIGHT):
            shade = int(18 + 15 * (y / FRAME_HEIGHT))
            frame[y, :] = (shade + 5, shade, shade - 5)

        # Simulated dynamic pulse avatar
        cx = int(FRAME_WIDTH / 2 + 60 * np.sin(self._sim_tick * 0.05))
        cy = int(FRAME_HEIGHT / 2 + 30 * np.cos(self._sim_tick * 0.05))
        radius = int(70 + 8 * np.sin(self._sim_tick * 0.1))

        # Face avatar circle
        cv2.circle(frame, (cx, cy), radius, (60, 75, 95), -1)
        cv2.circle(frame, (cx, cy), radius, (0, 215, 255), 2)
        # Eyes
        cv2.circle(frame, (cx - 24, cy - 15), 8, (220, 220, 220), -1)
        cv2.circle(frame, (cx + 24, cy - 15), 8, (220, 220, 220), -1)
        # Smile curve
        cv2.ellipse(frame, (cx, cy + 18), (28, 16), 0, 0, 180, (0, 215, 255), 2)

        # Simulated badge
        cv2.putText(
            frame,
            f"SIMULATED FEED [{self._mode.upper()}] - {datetime.now().strftime('%H:%M:%S')}",
            (14, 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 200, 230),
            1,
            cv2.LINE_AA,
        )
        return frame

    def run(self) -> None:
        """Main camera acquisition loop running in dedicated thread."""
        with self._source_lock:
            source = self.camera_source
        simulate_requested = (
            os.environ.get("AI_CARE_SIMULATE_CAMERA") == "1"
            or os.environ.get("AI_CARE_TEST_MODE") == "1"
            or (isinstance(source, int) and source < 0)
        )
        if not simulate_requested:
            if not self._open_source(source):
                if isinstance(source, int) and source >= 0:
                    for candidate in self.list_available_cameras(6):
                        if candidate != source and self._open_source(candidate):
                            source = self.camera_source = candidate
                            self.camera_index = candidate
                            break
                self._retry_after = time.monotonic() + 2.0
                if not self._is_hardware_available:
                    logger.warning("Camera source unavailable; capture will retry and use simulation meanwhile")
        else:
            self._is_hardware_available = False
            logger.info("Running in Simulation Camera Mode (test/simulation requested).")

        while self._running:
            with self._source_lock:
                requested = self._requested_source
                self._requested_source = None
            if requested is not None:
                if self._cap is not None:
                    self._cap.release()
                self._cap = None
                self._is_hardware_available = False
                self.camera_source = source = requested
                simulate_requested = isinstance(source, int) and source < 0
                if not simulate_requested:
                    if not self._open_source(source):
                        self._retry_after = time.monotonic() + 2.0
            if self._paused:
                time.sleep(0.05)
                continue

            raw_frame: Optional[np.ndarray] = None
            capture_valid = False
            if not simulate_requested and not self._is_hardware_available and time.monotonic() >= self._retry_after:
                self._open_source(source)
                self._retry_after = time.monotonic() + 2.0
            if self._is_hardware_available and self._cap is not None:
                ret, frame = self._cap.read()
                if (not ret or frame is None or frame.size == 0) and isinstance(source, str) and Path(source).is_file():
                    self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ret, frame = self._cap.read()
                if ret and frame is not None and frame.size > 0:
                    raw_frame = frame
                    capture_valid = True
                else:
                    raw_frame = self._generate_simulated_frame()
                    capture_valid = False
                    if isinstance(source, str) and not Path(source).is_file():
                        self._is_hardware_available = False
                        self._cap.release()
                        self._cap = None
                        self._retry_after = time.monotonic() + 2.0
            else:
                raw_frame = self._generate_simulated_frame()

            with self._frame_lock:
                self._latest_raw_frame = raw_frame.copy()
                self.latest_capture_pts = time.monotonic()
                self.latest_capture_valid = capture_valid

            # Execute active frame processors
            annotated = raw_frame.copy()
            for proc in self._frame_processors:
                try:
                    annotated = proc(annotated)
                except Exception as e:
                    logger.debug("Processor error: %s", e)

            with self._frame_lock:
                self._latest_annotated_frame = annotated

            # Emit Qt signals if available
            if QT_AVAILABLE:
                try:
                    if hasattr(self, "raw_frame_ready"):
                        self.raw_frame_ready.emit(raw_frame)
                    if hasattr(self, "frame_ready"):
                        # Convert to QImage for immediate UI rendering (deep copy to avoid heap corruption across threads)
                        rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
                        h, w, ch = rgb.shape
                        q_img = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
                        self.frame_ready.emit(q_img)
                except Exception as e:
                    logger.debug("Qt signal emission error: %s", e)

            time.sleep(1.0 / self._fps)

        if self._cap is not None:
            self._cap.release()
            self._cap = None
            logger.info("Released camera capture hardware.")
