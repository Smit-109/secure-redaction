"""Offline OCR adapter interface and RapidOCR implementation with coverage/confidence."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from core.errors import ErrorCode, RedactionError
from core.extract import TextSpan
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.worker import run_python_worker


@dataclass(frozen=True)
class OcrPageResult:
    page_index: int
    attempted: bool
    spans: list[TextSpan]
    mean_confidence: float | None
    low_confidence: bool
    warnings: list[str]


class OcrEngine(Protocol):
    """Interface for pluggable offline OCR adapters."""

    name: str

    def recognize_image(
        self, image_path: Path, page_index: int, *, min_confidence: float = 0.6
    ) -> OcrPageResult: ...


def _ocr_box_to_char_boxes(
    poly: list[list[float]],
    text: str,
    width_px: int,
    height_px: int,
) -> list[tuple[float, float, float, float] | None]:
    """Approximate per-character normalized boxes proportionally along OCR polygon width."""
    xs = [float(pt[0]) for pt in poly]
    ys = [float(pt[1]) for pt in poly]
    nx0 = max(0.0, min(1.0, min(xs) / width_px))
    ny0 = max(0.0, min(1.0, min(ys) / height_px))
    nx1 = max(0.0, min(1.0, max(xs) / width_px))
    ny1 = max(0.0, min(1.0, max(ys) / height_px))
    n = max(1, len(text))
    dx = (nx1 - nx0) / n
    boxes: list[tuple[float, float, float, float] | None] = []
    for i in range(len(text)):
        cx0 = nx0 + i * dx
        cx1 = min(1.0, cx0 + max(dx, 1.0 / width_px))
        boxes.append((cx0, ny0, cx1, ny1))
    return boxes


def _run_rapidocr_in_process(
    image_path: Path,
    page_index: int,
    min_confidence: float,
) -> dict[str, Any]:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return {
            "page_index": page_index,
            "attempted": False,
            "spans": [],
            "mean_confidence": None,
            "low_confidence": True,
            "warnings": ["Offline OCR engine (rapidocr-onnxruntime) is not installed"],
        }

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w_px, h_px = rgb.size

    ocr = RapidOCR()
    res, _ = ocr(str(image_path))
    if not res:
        return {
            "page_index": page_index,
            "attempted": True,
            "spans": [],
            "mean_confidence": 0.0,
            "low_confidence": True,
            "warnings": [
                f"Page {page_index + 1}: OCR found no readable text; manual visual inspection required"
            ],
        }

    spans: list[dict[str, Any]] = []
    confs: list[float] = []
    for item in res:
        poly, text, conf = item[0], str(item[1]), float(item[2])
        confs.append(conf)
        cboxes = _ocr_box_to_char_boxes(poly, text, w_px, h_px)
        spans.append(
            {
                "text": text,
                "char_boxes": [list(b) if b is not None else None for b in cboxes],
                "confidence": conf,
            }
        )

    mean_conf = sum(confs) / len(confs) if confs else 0.0
    low_conf = mean_conf < min_confidence or any(c < min_confidence for c in confs)
    warnings: list[str] = []
    if low_conf:
        warnings.append(
            f"Page {page_index + 1}: OCR confidence below threshold "
            f"(mean={mean_conf:.2f} < {min_confidence:.2f}); manual review required"
        )

    return {
        "page_index": page_index,
        "attempted": True,
        "spans": spans,
        "mean_confidence": round(mean_conf, 4),
        "low_confidence": low_conf,
        "warnings": warnings,
    }


class RapidOcrEngine:
    """Isolated RapidOCR engine executing in a worker subprocess."""

    name = "rapidocr-onnxruntime"

    def __init__(self, limits: ResourceLimits = DEFAULT_LIMITS) -> None:
        self.limits = limits

    def recognize_image(
        self, image_path: Path, page_index: int, *, min_confidence: float = 0.6
    ) -> OcrPageResult:
        raw = run_python_worker(
            "core.ocr",
            {
                "image_path": str(image_path),
                "page_index": page_index,
                "min_confidence": min_confidence,
            },
            cwd=image_path.parent,
            limits=self.limits,
        )
        spans = [
            TextSpan(
                page_index=page_index,
                text=str(sp["text"]),
                char_boxes=[tuple(b) if b is not None else None for b in sp["char_boxes"]],  # type: ignore[misc]
                source_type="ocr_rule",
                confidence=float(sp["confidence"]),
            )
            for sp in raw["spans"]
        ]
        return OcrPageResult(
            page_index=page_index,
            attempted=bool(raw["attempted"]),
            spans=spans,
            mean_confidence=raw["mean_confidence"],
            low_confidence=bool(raw["low_confidence"]),
            warnings=list(raw["warnings"]),
        )


def _worker_main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        out = _run_rapidocr_in_process(
            Path(req["image_path"]),
            int(req["page_index"]),
            float(req.get("min_confidence", 0.6)),
        )
        sys.stdout.write(json.dumps(out))
        return 0
    except RedactionError as exc:
        sys.stdout.write(json.dumps(exc.to_dict()))
        return 1
    except Exception as exc:
        sys.stdout.write(json.dumps(RedactionError(ErrorCode.WORKER_FAILED, str(exc)).to_dict()))
        return 1


if __name__ == "__main__":
    raise SystemExit(_worker_main())
