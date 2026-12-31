"""Safe PDF/image ingestion, header verification, and bounded metadata inspection."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pikepdf

from core.errors import ErrorCode, RedactionError
from core.geometry import PageGeometry, intersect_boxes, normalize_rotation
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.storage import private_workdir, quarantine_copy, sha256_file, validate_input_file
from core.worker import run_python_worker


@dataclass(frozen=True)
class DocumentInspection:
    """Validated metadata and geometry extracted from an untrusted source document."""

    source_sha256: str
    source_format: str  # "pdf" | "png" | "jpeg"
    size_bytes: int
    page_count: int
    pages: list[PageGeometry]
    is_encrypted: bool
    has_attachments: bool
    has_annotations: bool
    has_forms: bool
    has_javascript: bool
    has_metadata: bool
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_sha256": self.source_sha256,
            "source_format": self.source_format,
            "size_bytes": self.size_bytes,
            "page_count": self.page_count,
            "pages": [
                {
                    "page_index": p.page_index,
                    "media_box": list(p.media_box),
                    "crop_box": list(p.crop_box),
                    "rotation": p.rotation,
                    "display_width_pt": p.display_width_pt,
                    "display_height_pt": p.display_height_pt,
                }
                for p in self.pages
            ],
            "is_encrypted": self.is_encrypted,
            "has_attachments": self.has_attachments,
            "has_annotations": self.has_annotations,
            "has_forms": self.has_forms,
            "has_javascript": self.has_javascript,
            "has_metadata": self.has_metadata,
            "warnings": self.warnings,
        }


def detect_magic_format(path: Path) -> str:
    """Identify file format from magic bytes without trusting extension."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        head = os.read(fd, 1024)
    finally:
        os.close(fd)

    # PDF spec allows up to 1024 leading bytes before %PDF-
    if b"%PDF-" in head:
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    raise RedactionError(
        ErrorCode.UNSUPPORTED_FORMAT,
        "Unsupported or unrecognized file format (expected PDF, PNG, or JPEG)",
    )


def _inspect_pdf_in_process(quarantined_pdf: Path, limits: ResourceLimits) -> dict[str, Any]:
    """Bounded inspection of a quarantined PDF inside the worker process."""
    try:
        pdf = pikepdf.open(quarantined_pdf)
    except pikepdf.PasswordError as exc:
        raise RedactionError(
            ErrorCode.ENCRYPTED_PDF_UNSUPPORTED,
            "Encrypted or password-protected PDFs are not supported yet",
        ) from exc
    except pikepdf.PdfError as exc:
        raise RedactionError(
            ErrorCode.MALFORMED_PDF,
            f"Malformed PDF rejected: {exc}",
        ) from exc

    with pdf:
        if pdf.is_encrypted:
            raise RedactionError(
                ErrorCode.ENCRYPTED_PDF_UNSUPPORTED,
                "Encrypted PDF rejected",
            )
        obj_count = len(pdf.objects)
        if obj_count > limits.max_pdf_objects:
            raise RedactionError(
                ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                f"PDF object count exceeds limit ({obj_count} > {limits.max_pdf_objects})",
            )
        page_count = len(pdf.pages)
        if page_count <= 0:
            raise RedactionError(ErrorCode.MALFORMED_PDF, "PDF contains zero pages")
        if page_count > limits.max_pages:
            raise RedactionError(
                ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                f"PDF page count exceeds limit ({page_count} > {limits.max_pages})",
            )

        root = pdf.Root
        has_attachments = (
            "/EmbeddedFiles" in root.get("/Names", {})
            if isinstance(root.get("/Names"), pikepdf.Dictionary)
            else False
        )
        has_forms = "/AcroForm" in root
        has_metadata = "/Metadata" in root or bool(pdf.docinfo)
        has_javascript = "/OpenAction" in root or "/AA" in root
        if not has_javascript and isinstance(root.get("/Names"), pikepdf.Dictionary):
            has_javascript = "/JavaScript" in root["/Names"]

        has_annotations = False
        pages_out: list[dict[str, Any]] = []
        warnings: list[str] = []

        for idx, page in enumerate(pdf.pages):
            mbox_raw = page.mediabox
            if len(mbox_raw) != 4:
                raise RedactionError(ErrorCode.MALFORMED_PDF, f"Invalid MediaBox on page {idx + 1}")
            mbox = tuple(float(v) for v in mbox_raw)
            if len(mbox) != 4:
                raise RedactionError(ErrorCode.MALFORMED_PDF, f"Invalid MediaBox on page {idx + 1}")

            mw = abs(mbox[2] - mbox[0])
            mh = abs(mbox[3] - mbox[1])
            if mw <= 0 or mh <= 0:
                raise RedactionError(ErrorCode.MALFORMED_PDF, f"Empty MediaBox on page {idx + 1}")
            if mw > limits.max_page_width_pt or mh > limits.max_page_height_pt:
                raise RedactionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED,
                    f"Page {idx + 1} dimensions exceed safe bounds",
                )

            cbox_raw = page.get("/CropBox", mbox_raw)
            cbox_tuple = tuple(float(v) for v in cbox_raw)
            if len(cbox_tuple) != 4:
                raise RedactionError(ErrorCode.MALFORMED_PDF, f"Invalid CropBox on page {idx + 1}")
            cbox = intersect_boxes(mbox, cbox_tuple)  # type: ignore[arg-type]

            rot = normalize_rotation(int(page.get("/Rotate", 0)))
            if "/Annots" in page and len(page["/Annots"]) > 0:
                has_annotations = True
            if not has_javascript and "/AA" in page:
                has_javascript = True

            pages_out.append(
                {
                    "page_index": idx,
                    "media_box": list(mbox),
                    "crop_box": list(cbox),
                    "rotation": rot,
                }
            )

        if has_attachments:
            warnings.append("Source PDF contains embedded attachments (stripped on raster export)")
        if has_annotations:
            warnings.append("Source PDF contains annotations (stripped on raster export)")
        if has_forms:
            warnings.append("Source PDF contains AcroForm fields (stripped on raster export)")
        if has_javascript:
            warnings.append("Source PDF contains active actions/JavaScript (stripped on raster export)")
        if has_metadata:
            warnings.append("Source PDF contains document metadata (stripped on raster export)")

        return {
            "page_count": page_count,
            "pages": pages_out,
            "is_encrypted": False,
            "has_attachments": has_attachments,
            "has_annotations": has_annotations,
            "has_forms": has_forms,
            "has_javascript": has_javascript,
            "has_metadata": has_metadata,
            "warnings": warnings,
        }


def _inspect_image_in_process(quarantined_img: Path, limits: ResourceLimits) -> dict[str, Any]:
    import zlib

    from PIL import Image, ImageOps, UnidentifiedImageError

    Image.MAX_IMAGE_PIXELS = limits.max_page_pixels
    try:
        with Image.open(quarantined_img) as img:
            img.verify()
        with Image.open(quarantined_img) as raw_img:
            transposed = ImageOps.exif_transpose(raw_img)
            w_px, h_px = transposed.size
    except Image.DecompressionBombError as exc:
        raise RedactionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
            "Image exceeds pixel decompression limit",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError, zlib.error) as exc:
        raise RedactionError(
            ErrorCode.MALFORMED_PDF,
            f"Image validation failed: {type(exc).__name__}",
        ) from exc

    if w_px <= 0 or h_px <= 0 or w_px * h_px > limits.max_page_pixels:
        raise RedactionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
            f"Image pixel count invalid or exceeds limit ({w_px * h_px} > {limits.max_page_pixels})",
        )
    w_pt = w_px * 72.0 / 200.0
    h_pt = h_px * 72.0 / 200.0
    return {
        "page_count": 1,
        "pages": [
            {
                "page_index": 0,
                "media_box": [0.0, 0.0, w_pt, h_pt],
                "crop_box": [0.0, 0.0, w_pt, h_pt],
                "rotation": 0,
            }
        ],
        "is_encrypted": False,
        "has_attachments": False,
        "has_annotations": False,
        "has_forms": False,
        "has_javascript": False,
        "has_metadata": True,
        "warnings": ["Image EXIF/metadata will be stripped on sanitized export"],
    }


def inspect_document(
    input_path: Path,
    *,
    limits: ResourceLimits = DEFAULT_LIMITS,
    allow_symlinks: bool = False,
) -> DocumentInspection:
    """Validate and inspect an untrusted PDF or image in an isolated subprocess."""
    resolved = validate_input_file(input_path, max_bytes=limits.max_file_bytes, allow_symlinks=allow_symlinks)
    fmt = detect_magic_format(resolved)
    digest = sha256_file(resolved)
    size_bytes = resolved.stat().st_size

    with private_workdir("sredact_inspect_") as workdir:
        q_path = quarantine_copy(resolved, workdir, f"input.{fmt}")
        data = run_python_worker(
            "core.ingest",
            {
                "input_path": str(q_path),
                "format": fmt,
                "limits": {
                    "max_pages": limits.max_pages,
                    "max_pdf_objects": limits.max_pdf_objects,
                    "max_page_width_pt": limits.max_page_width_pt,
                    "max_page_height_pt": limits.max_page_height_pt,
                    "max_page_pixels": limits.max_page_pixels,
                },
            },
            cwd=workdir,
            limits=limits,
            apply_as_limit=True,
        )

    pages = [
        PageGeometry(
            page_index=int(p["page_index"]),
            media_box=tuple(float(v) for v in p["media_box"]),  # type: ignore[arg-type]
            crop_box=tuple(float(v) for v in p["crop_box"]),  # type: ignore[arg-type]
            rotation=int(p["rotation"]),
        )
        for p in data["pages"]
    ]
    return DocumentInspection(
        source_sha256=digest,
        source_format=fmt,
        size_bytes=size_bytes,
        page_count=int(data["page_count"]),
        pages=pages,
        is_encrypted=bool(data["is_encrypted"]),
        has_attachments=bool(data["has_attachments"]),
        has_annotations=bool(data["has_annotations"]),
        has_forms=bool(data["has_forms"]),
        has_javascript=bool(data["has_javascript"]),
        has_metadata=bool(data["has_metadata"]),
        warnings=list(data["warnings"]),
    )


def _worker_main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        lim_raw = req.get("limits", {})
        limits = ResourceLimits(
            max_pages=int(lim_raw.get("max_pages", DEFAULT_LIMITS.max_pages)),
            max_pdf_objects=int(lim_raw.get("max_pdf_objects", DEFAULT_LIMITS.max_pdf_objects)),
            max_page_width_pt=float(lim_raw.get("max_page_width_pt", DEFAULT_LIMITS.max_page_width_pt)),
            max_page_height_pt=float(lim_raw.get("max_page_height_pt", DEFAULT_LIMITS.max_page_height_pt)),
            max_page_pixels=int(lim_raw.get("max_page_pixels", DEFAULT_LIMITS.max_page_pixels)),
        )
        fmt = req.get("format", "pdf")
        in_path = Path(req["input_path"])
        if fmt in ("png", "jpeg"):
            out = _inspect_image_in_process(in_path, limits)
        else:
            out = _inspect_pdf_in_process(in_path, limits)
        sys.stdout.write(json.dumps(out))
        return 0
    except RedactionError as exc:
        sys.stdout.write(json.dumps(exc.to_dict()))
        return 1
    except Exception as exc:
        sys.stdout.write(
            json.dumps(
                RedactionError(ErrorCode.MALFORMED_PDF, f"Inspection error: {type(exc).__name__}").to_dict()
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(_worker_main())
