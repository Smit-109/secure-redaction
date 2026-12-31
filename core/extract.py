"""Isolated born-digital PDF text extraction with character bounding boxes."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTChar, LTContainer, LTTextLine

from core.errors import ErrorCode, RedactionError
from core.geometry import PageGeometry, pdfminer_rect_to_normalized_display
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.worker import run_python_worker


@dataclass(frozen=True)
class TextSpan:
    """Extracted text line/segment with per-character normalized display boxes."""

    page_index: int
    text: str
    char_boxes: list[tuple[float, float, float, float] | None]
    source_type: str  # "text_rule" | "ocr_rule"
    confidence: float


def _collect_text_lines(element: Any, out: list[LTTextLine]) -> None:
    if isinstance(element, LTTextLine):
        out.append(element)
        return
    if isinstance(element, LTContainer):
        for child in element:
            _collect_text_lines(child, out)


def _extract_pdf_text_in_process(
    pdf_path: Path,
    pages_raw: list[dict[str, Any]],
) -> dict[int, list[dict[str, Any]]]:
    geoms = [
        PageGeometry(
            page_index=int(p["page_index"]),
            media_box=tuple(float(v) for v in p["media_box"]),  # type: ignore[arg-type]
            crop_box=tuple(float(v) for v in p["crop_box"]),  # type: ignore[arg-type]
            rotation=int(p["rotation"]),
        )
        for p in pages_raw
    ]
    result: dict[int, list[dict[str, Any]]] = {g.page_index: [] for g in geoms}
    laparams = LAParams(detect_vertical=True)

    for page_idx, layout in enumerate(extract_pages(str(pdf_path), laparams=laparams)):
        if page_idx >= len(geoms):
            break
        geom = geoms[page_idx]
        lines: list[LTTextLine] = []
        _collect_text_lines(layout, lines)

        for line in lines:
            chars: list[str] = []
            boxes: list[list[float] | None] = []
            for item in line:
                if isinstance(item, LTChar):
                    ch = item.get_text()
                    if ch in ("\n", "\r"):
                        continue
                    norm = pdfminer_rect_to_normalized_display(item.bbox, geom)
                    chars.append(ch)
                    boxes.append(list(norm) if norm is not None else None)
                else:
                    # LTAnno spaces or non-positioned glue
                    txt = getattr(item, "get_text", lambda: "")()
                    for ch in txt:
                        if ch in ("\n", "\r"):
                            continue
                        chars.append(ch)
                        boxes.append(None)
            line_text = "".join(chars).strip()
            if line_text:
                # Trim leading/trailing whitespace cleanly while preserving char_boxes index alignment
                raw_text = "".join(chars)
                result[page_idx].append({"text": raw_text, "char_boxes": boxes})
    return result


def extract_born_digital_text(
    quarantined_pdf: Path,
    pages: list[PageGeometry],
    *,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> dict[int, list[TextSpan]]:
    """Extract positioned born-digital text lines per page in an isolated subprocess."""
    payload = {
        "pdf_path": str(quarantined_pdf),
        "pages": [
            {
                "page_index": p.page_index,
                "media_box": list(p.media_box),
                "crop_box": list(p.crop_box),
                "rotation": p.rotation,
            }
            for p in pages
        ],
    }
    raw = run_python_worker(
        "core.extract",
        payload,
        cwd=quarantined_pdf.parent,
        limits=limits,
    )
    spans_by_page: dict[int, list[TextSpan]] = {}
    for k, items in raw["pages"].items():
        pidx = int(k)
        spans_by_page[pidx] = [
            TextSpan(
                page_index=pidx,
                text=str(it["text"]),
                char_boxes=[tuple(b) if b is not None else None for b in it["char_boxes"]],  # type: ignore[misc]
                source_type="text_rule",
                confidence=1.0,
            )
            for it in items
        ]
    return spans_by_page


def _worker_main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        out = _extract_pdf_text_in_process(Path(req["pdf_path"]), req["pages"])
        sys.stdout.write(json.dumps({"pages": {str(k): v for k, v in out.items()}}))
        return 0
    except RedactionError as exc:
        sys.stdout.write(json.dumps(exc.to_dict()))
        return 1
    except Exception as exc:
        sys.stdout.write(json.dumps(RedactionError(ErrorCode.WORKER_FAILED, str(exc)).to_dict()))
        return 1


if __name__ == "__main__":
    raise SystemExit(_worker_main())
