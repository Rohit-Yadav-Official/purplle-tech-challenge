from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import cv2
import yaml


def calibrate_line(video_path: str, output_path: str, cooldown_ms: int) -> None:
    frame = _load_first_frame(video_path)

    clicks: List[Tuple[int, int]] = []
    saved = False

    def on_mouse(event: int, x: int, y: int, _flags: int, _param: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            clicks.append((x, y))

    window = "Line Calibration"
    cv2.namedWindow(window)
    cv2.setMouseCallback(window, on_mouse)

    while True:
        canvas = frame.copy()
        for point in clicks:
            cv2.circle(canvas, point, 4, (0, 255, 0), -1)
        if len(clicks) >= 2:
            cv2.line(canvas, clicks[0], clicks[1], (0, 255, 255), 2)
        cv2.putText(
            canvas,
            "Click 2 points. Optional: click outside point. Press 's' to save, ESC to exit.",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
        )
        cv2.imshow(window, canvas)
        key = cv2.waitKey(20) & 0xFF
        if key == ord("s") and len(clicks) >= 2:
            _write_line_payload(clicks, output_path, cooldown_ms)
            saved = True
            break
        if key == 27:
            if len(clicks) >= 2:
                _write_line_payload(clicks, output_path, cooldown_ms)
                saved = True
            break

    cv2.destroyAllWindows()
    if saved:
        print(f"Saved line config to {Path(output_path).resolve()}")


def calibrate_zones(video_path: str, camera_id: str, output_path: str, dwell_sec: int) -> None:
    frame = _load_first_frame(video_path)

    zones: List[dict] = []
    points: List[Tuple[int, int]] = []
    saved = False

    def on_mouse(event: int, x: int, y: int, _flags: int, _param: object) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            points.append((x, y))
        if event == cv2.EVENT_RBUTTONDOWN and points:
            points.pop()

    window = "Zone Calibration"
    cv2.namedWindow(window)
    cv2.setMouseCallback(window, on_mouse)

    while True:
        canvas = frame.copy()
        for point in points:
            cv2.circle(canvas, point, 3, (0, 255, 0), -1)
        for idx in range(1, len(points)):
            cv2.line(canvas, points[idx - 1], points[idx], (0, 255, 0), 1)
        if len(points) >= 3:
            cv2.line(canvas, points[-1], points[0], (0, 255, 0), 1)
        for zone in zones:
            poly = zone["polygon"]
            for idx in range(1, len(poly)):
                cv2.line(canvas, tuple(poly[idx - 1]), tuple(poly[idx]), (255, 0, 0), 1)
            if poly:
                cv2.line(canvas, tuple(poly[-1]), tuple(poly[0]), (255, 0, 0), 1)
        cv2.putText(
            canvas,
            "Left click: add point. Right click: undo. 'n': next zone. 's': save. ESC: exit.",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
        )
        cv2.imshow(window, canvas)
        key = cv2.waitKey(20) & 0xFF
        if key == ord("n") and len(points) >= 3:
            zone_id = input("Zone id (e.g. FOH, TOP_RACK): ").strip()
            sku_zone = input("SKU/brand (optional, press Enter to skip): ").strip() or None
            zones.append(
                {
                    "zone_id": zone_id,
                    "camera_id": camera_id,
                    "sku_zone": sku_zone,
                    "polygon": [[int(x), int(y)] for x, y in points],
                }
            )
            points = []
        if key == ord("s"):
            if zones:
                _write_zone_payload(zones, output_path, dwell_sec)
                saved = True
            break
        if key == 27:
            if zones:
                _write_zone_payload(zones, output_path, dwell_sec)
                saved = True
            break

    cv2.destroyAllWindows()
    if saved:
        print(f"Saved zone config to {Path(output_path).resolve()}")


def _write_line_payload(clicks: List[Tuple[int, int]], output_path: str, cooldown_ms: int) -> None:
    outside_sign = -1
    if len(clicks) >= 3:
        outside_sign = _line_side(clicks[0], clicks[1], clicks[2])
    payload = {
        "line": {
            "p1": [int(clicks[0][0]), int(clicks[0][1])],
            "p2": [int(clicks[1][0]), int(clicks[1][1])],
            "outside_sign": int(outside_sign),
            "cooldown_ms": int(cooldown_ms),
        }
    }
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(yaml.safe_dump(payload, sort_keys=False))


def _write_zone_payload(zones: List[dict], output_path: str, dwell_sec: int) -> None:
    payload = {
        "zones": {
            "enabled": True,
            "dwell_emit_sec": int(dwell_sec),
            "items": zones,
        }
    }
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(yaml.safe_dump(payload, sort_keys=False))


def _line_side(p1: Tuple[int, int], p2: Tuple[int, int], point: Tuple[int, int]) -> int:
    x1, y1 = p1
    x2, y2 = p2
    px, py = point
    cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
    if cross > 0:
        return 1
    if cross < 0:
        return -1
    return 0


def _load_first_frame(source_path: str) -> "cv2.Mat":
    path = Path(source_path)
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".bmp"}:
        frame = cv2.imread(str(path))
        if frame is None:
            raise RuntimeError(f"Failed to read image: {source_path}")
        return frame
    capture = cv2.VideoCapture(source_path)
    ok, frame = capture.read()
    capture.release()
    if not ok:
        raise RuntimeError(f"Failed to read source: {source_path}")
    return frame
