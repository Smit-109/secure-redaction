"""Isolated page rendering to RGB24 images with strict pixel and timeout bounds."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from core.errors import ErrorCode, RedactionError
from core.geometry import PageGeometry
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.worker import run_python_worker


def _render_pdf_pages_in_process(
    pdf_path: Path,
    out_dir: Path,
    dpi: int,
    page_indices: list[int] | None,
    limits: ResourceLimits,
) -> list[dict[str, Any]]:
    if dpi < limits.min_render_dpi or dpi > limits.max_render_dpi:
        raise RedactionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
            f"Render DPI {dpi} outside allowed [{limits.min_render_dpi}, {limits.max_render_dpi}]",
        )

    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as exc:
        raise RedactionError(ErrorCode.MALFORMED_PDF, f"PDFium failed to open PDF: {exc}") from exc

    rendered: list[dict[str, Any]] = []
    total_pixels = 0
    try:
        n_pages = len(doc)
        if n_pages > limits.max_pages:
            raise RedactionError(ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Page count exceeds limit")
        targets = page_indices if page_indices is not None else list(range(n_pages))
        scale = dpi / 72.0

        for idx in targets:
            if idx < 0 or idx >= n_pages:
                raise RedactionError(ErrorCode.INVALID_PLAN, f"Page index out of range: {idx}")
            page = doc[idx]
            try:
                w_pt, h_pt = page.get_size()
                est_px = int((w_pt * scale) * (h_pt * scale))
                if est_px > limits.max_page_pixels:
                    raise RedactionError(
                        ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                        f"Page {idx + 1} estimated pixels ({est_px}) exceed limit ({limits.max_page_pixels})",
                    )
                bitmap = page.render(scale=scale, rotation=0)
                pil_img = bitmap.to_pil().convert("RGB")
                actual_px = pil_img.width * pil_img.height
                if actual_px > limits.max_page_pixels:
                    raise RedactionError(
                        ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                        f"Page {idx + 1} rendered pixels ({actual_px}) exceed limit",
                    )
                total_pixels += actual_px
                if total_pixels > limits.max_total_pixels:
                    raise RedactionError(
                        ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                        "Total rendered pixel budget exceeded",
                    )
                out_file = out_dir / f"page_{idx:05d}.png"
                pil_img.save(out_file, format="PNG", compress_level=1)
                rendered.append(
                    {
                        "page_index": idx,
                        "image_path": str(out_file),
                        "width_px": pil_img.width,
                        "height_px": pil_img.height,
                    }
                )
            finally:
                page.close()
    finally:
        doc.close()

    return rendered


def render_document_pages(
    quarantined_source: Path,
    source_format: str,
    out_dir: Path,
    *,
    dpi: int = 200,
    page_indices: list[int] | None = None,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> list[dict[str, Any]]:
    """Render pages of a quarantined document into out_dir inside an isolated worker."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if source_format in ("png", "jpeg"):
        Image.MAX_IMAGE_PIXELS = limits.max_page_pixels
        try:
            with Image.open(quarantined_source) as raw_img:
                img = ImageOps.exif_transpose(raw_img).convert("RGB")
        except Exception as exc:
            raise RedactionError(ErrorCode.MALFORMED_PDF, f"Failed to decode image: {exc}") from exc
        if img.width * img.height > limits.max_page_pixels:
            raise RedactionError(ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Image exceeds max pixel cap")
        out_file = out_dir / "page_00000.png"
        img.save(out_file, format="PNG", compress_level=1)
        return [
            {
                "page_index": 0,
                "image_path": str(out_file),
                "width_px": img.width,
                "height_px": img.height,
            }
        ]

    if source_format != "pdf":
        raise RedactionError(ErrorCode.UNSUPPORTED_FORMAT, f"Unsupported format: {source_format}")

    res = run_python_worker(
        "core.render",
        {
            "pdf_path": str(quarantined_source),
            "out_dir": str(out_dir),
            "dpi": dpi,
            "page_indices": page_indices,
            "limits": {
                "max_pages": limits.max_pages,
                "max_render_dpi": limits.max_render_dpi,
                "min_render_dpi": limits.min_render_dpi,
                "max_page_pixels": limits.max_page_pixels,
                "max_total_pixels": limits.max_total_pixels,
            },
        },
        cwd=out_dir,
        limits=limits,
    )
    return list(res["pages"])


def expected_pixel_size(geom: PageGeometry, dpi: int) -> tuple[int, int]:
    """Compute approximate expected pixel dimensions for preview/validation."""
    scale = dpi / 72.0
    return (max(1, round(geom.display_width_pt * scale)), max(1, round(geom.display_height_pt * scale)))


def _worker_main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        lim = req.get("limits", {})
        limits = ResourceLimits(
            max_pages=int(lim.get("max_pages", DEFAULT_LIMITS.max_pages)),
            max_render_dpi=int(lim.get("max_render_dpi", DEFAULT_LIMITS.max_render_dpi)),
            min_render_dpi=int(lim.get("min_render_dpi", DEFAULT_LIMITS.min_render_dpi)),
            max_page_pixels=int(lim.get("max_page_pixels", DEFAULT_LIMITS.max_page_pixels)),
            max_total_pixels=int(lim.get("max_total_pixels", DEFAULT_LIMITS.max_total_pixels)),
        )
        pages = _render_pdf_pages_in_process(
            Path(req["pdf_path"]),
            Path(req["out_dir"]),
            int(req["dpi"]),
            req.get("page_indices"),
            limits,
        )
        sys.stdout.write(json.dumps({"pages": pages}))
        return 0
    except RedactionError as exc:
        sys.stdout.write(json.dumps(exc.to_dict()))
        return 1
    except Exception as exc:
        sys.stdout.write(json.dumps(RedactionError(ErrorCode.WORKER_FAILED, str(exc)).to_dict()))
        return 1


if __name__ == "__main__":
    raise SystemExit(_worker_main())
