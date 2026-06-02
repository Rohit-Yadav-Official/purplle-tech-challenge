from __future__ import annotations

import argparse
from pathlib import Path

from .calibrate import calibrate_line, calibrate_zones
from .config import load_config
from .pipeline import run_pipeline


def _resolve_override(path_value: str) -> str:
    path = Path(path_value)
    return str(path.resolve()) if not path.is_absolute() else str(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Retail store intelligence pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run detection pipeline")
    run_parser.add_argument("--config", default="config.sample.yaml")
    run_parser.add_argument("--video", default=None)
    run_parser.add_argument("--start-time", default=None)
    run_parser.add_argument("--device", default=None)

    calibrate_parser = subparsers.add_parser(
        "calibrate-line", help="Calibrate entry/exit line"
    )
    calibrate_parser.add_argument("--video", required=True)
    calibrate_parser.add_argument("--output", default="line.yaml")
    calibrate_parser.add_argument("--cooldown-ms", default=1500, type=int)

    zones_parser = subparsers.add_parser(
        "calibrate-zones", help="Calibrate zone polygons"
    )
    zones_parser.add_argument("--video", required=True)
    zones_parser.add_argument("--camera-id", required=True)
    zones_parser.add_argument("--output", default="zones.yaml")
    zones_parser.add_argument("--dwell-sec", default=30, type=int)

    args = parser.parse_args()

    if args.command == "calibrate-line":
        calibrate_line(args.video, args.output, args.cooldown_ms)
        return
    if args.command == "calibrate-zones":
        calibrate_zones(args.video, args.camera_id, args.output, args.dwell_sec)
        return

    config = load_config(args.config)
    if args.video:
        config = config.model_copy(update={"video_path": _resolve_override(args.video)})
    if args.start_time:
        config = config.model_copy(update={"start_time_utc": args.start_time})
    if args.device:
        detector = config.detector.model_copy(update={"device": args.device})
        config = config.model_copy(update={"detector": detector})

    run_pipeline(config)
