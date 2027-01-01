"""Independent multi-stack fail-closed verifier for sanitized PDFs and images."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pikepdf
from PIL import Image
from pypdf import PdfReader

from core.errors import ErrorCode, RedactionError
from core.geometry import PageGeometry
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.sanitize import SanitizedPageRecord
from core.storage import private_workdir
from core.worker import run_isolated_subprocess

FORBIDDEN_ROOT_KEYS = {
    "/AcroForm",
    "/Names",
    "/OpenAction",
    "/AA",
    "/Metadata",
    "/StructTreeRoot",
    "/Outlines",
    "/OCProperties",
    "/PieceInfo",
    "/JavaScript",
    "/JS",
    "/EmbeddedFiles",
    "/URI",
    "/MarkInfo",
}

FORBIDDEN_PAGE_KEYS = {
    "/Annots",
    "/AA",
    "/Metadata",
    "/PieceInfo",
    "/StructParents",
    "/Tabs",
    "/Trans",
    "/B",
}

FORBIDDEN_IMAGE_KEYS = {"/SMask", "/Mask", "/Alternates", "/Metadata", "/OPI"}


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    passed: bool
    detail_code: str
    message: str = ""

    def to_receipt_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "passed": self.passed,
            "detail_code": self.detail_code,
        }


@dataclass(frozen=True)
class VerificationReport:
    passed: bool
    checks: list[CheckResult]
    poppler_available: bool
    disagreement_detected: bool

    def require_passed(self) -> None:
        if self.disagreement_detected:
            raise RedactionError(
                ErrorCode.VERIFIER_DISAGREEMENT,
                "Independent verifiers disagreed on sanitized output; failing closed",
                details={"checks": [c.to_receipt_dict() for c in self.checks]},
            )
        if not self.passed:
            failed = [c.check_id for c in self.checks if not c.passed]
            raise RedactionError(
                ErrorCode.VERIFICATION_FAILED,
                f"Sanitized output failed verification checks: {', '.join(failed)}",
                details={"failed_checks": failed},
            )


def _check_pypdf_structure(
    pdf_path: Path,
    expected_pages: list[PageGeometry],
    canaries: list[str] | None,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    raw_bytes = pdf_path.read_bytes()

    # 1. Single revision check (no incremental history)
    eof_count = raw_bytes.count(b"%%EOF")
    has_prev = b"/Prev " in raw_bytes or b"/Prev\n" in raw_bytes or b"/Prev/" in raw_bytes
    results.append(
        CheckResult(
            check_id="single_revision_no_history",
            passed=(eof_count == 1 and not has_prev),
            detail_code="OK" if (eof_count == 1 and not has_prev) else f"EOF_{eof_count}_PREV_{has_prev}",
        )
    )

    try:
        reader = PdfReader(str(pdf_path), strict=True)
    except Exception as exc:
        results.append(CheckResult("pypdf_parse", False, "PARSE_ERROR", f"pypdf failed: {exc}"))
        return results

    results.append(CheckResult("pypdf_parse", True, "OK"))

    # Trailer /Root /Info checks
    trailer = reader.trailer
    has_info = "/Info" in trailer
    root = trailer["/Root"].get_object()
    forbidden_root_found = [k for k in FORBIDDEN_ROOT_KEYS if k in root]
    results.append(
        CheckResult(
            check_id="no_metadata_or_forbidden_root",
            passed=(not has_info and not forbidden_root_found),
            detail_code="OK"
            if (not has_info and not forbidden_root_found)
            else f"INFO_{has_info}_KEYS_{','.join(forbidden_root_found)}",
        )
    )

    # Page count and MediaBox check
    page_count_ok = len(reader.pages) == len(expected_pages)
    results.append(
        CheckResult(
            check_id="page_count_match",
            passed=page_count_ok,
            detail_code="OK" if page_count_ok else f"GOT_{len(reader.pages)}_EXP_{len(expected_pages)}",
        )
    )

    dim_ok = page_count_ok
    page_struct_ok = True
    extracted_text_total = 0

    for idx, page in enumerate(reader.pages):
        if idx < len(expected_pages):
            exp = expected_pages[idx]
            mb = page.mediabox
            w_pt = float(mb.width)
            h_pt = float(mb.height)
            if abs(w_pt - exp.display_width_pt) > 1.0 or abs(h_pt - exp.display_height_pt) > 1.0:
                dim_ok = False

        if int(page.get("/Rotate", 0)) != 0:
            page_struct_ok = False
        if any(k in page for k in FORBIDDEN_PAGE_KEYS):
            page_struct_ok = False

        res = page.get("/Resources", {})
        if hasattr(res, "get_object"):
            res = res.get_object()
        res_keys = set(res.keys()) if hasattr(res, "keys") else set()
        if not res_keys.issubset({"/XObject"}):
            page_struct_ok = False
        xobjs = res.get("/XObject", {})
        if hasattr(xobjs, "get_object"):
            xobjs = xobjs.get_object()
        if len(xobjs) != 1:
            page_struct_ok = False
        for xobj in xobjs.values():
            obj = xobj.get_object()
            if obj.get("/Subtype") != "/Image":
                page_struct_ok = False
            if any(k in obj for k in FORBIDDEN_IMAGE_KEYS):
                page_struct_ok = False

        txt = (page.extract_text() or "").strip()
        extracted_text_total += len(txt)

    results.append(CheckResult("page_dimensions_preserved", dim_ok, "OK" if dim_ok else "DIM_MISMATCH"))
    results.append(
        CheckResult(
            check_id="allowed_page_objects_only",
            passed=page_struct_ok,
            detail_code="OK" if page_struct_ok else "FORBIDDEN_PAGE_OBJECT",
        )
    )
    results.append(
        CheckResult(
            check_id="pypdf_zero_extracted_text",
            passed=(extracted_text_total == 0),
            detail_code="OK" if extracted_text_total == 0 else f"TEXT_LEN_{extracted_text_total}",
        )
    )

    if canaries:
        canary_hit = False
        for c in canaries:
            c_bytes = c.encode("utf-8")
            if c_bytes in raw_bytes:
                canary_hit = True
                break
        results.append(
            CheckResult(
                check_id="raw_bytes_canary_absent",
                passed=(not canary_hit),
                detail_code="OK" if not canary_hit else "CANARY_FOUND_IN_BYTES",
            )
        )

    return results


def _check_pikepdf_decoded_pixels(
    pdf_path: Path,
    page_records: list[SanitizedPageRecord],
    canaries: list[str] | None,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    pixels_clean = True
    decompressed_canary_hit = False

    try:
        pdf = pikepdf.open(pdf_path)
    except Exception:
        return [CheckResult("pikepdf_decoded_mask_pixels", False, "PIKEPDF_PARSE_ERROR")]

    with pdf:
        if len(pdf.pages) != len(page_records):
            return [CheckResult("pikepdf_decoded_mask_pixels", False, "PAGE_COUNT_MISMATCH")]

        for page, rec in zip(pdf.pages, page_records, strict=True):
            try:
                contents = page.get("/Contents")
                c_streams = (
                    list(contents)
                    if isinstance(contents, pikepdf.Array)
                    else ([contents] if contents is not None else [])
                )
                for c_obj in c_streams:
                    c_bytes = c_obj.read_bytes()
                    if b"BT" in c_bytes or b"Tj" in c_bytes or b"TJ" in c_bytes:
                        pixels_clean = False
                    if canaries and any(c.encode("utf-8") in c_bytes for c in canaries):
                        decompressed_canary_hit = True

                xobjs = page.get("/Resources", {}).get("/XObject", {})
                if len(xobjs) != 1:
                    pixels_clean = False
                    continue
                img_obj = next(iter(xobjs.values()))
                w = int(img_obj["/Width"])
                h = int(img_obj["/Height"])
                if w != rec.width_px or h != rec.height_px:
                    pixels_clean = False
                    continue
                raw = img_obj.read_bytes()
                if len(raw) != w * h * 3:
                    pixels_clean = False
                    continue
                if canaries and any(c.encode("utf-8") in raw for c in canaries):
                    decompressed_canary_hit = True
                img = Image.frombytes("RGB", (w, h), raw)
                for px0, py0, px1, py1 in rec.burned_pixel_rects:
                    crop = img.crop((px0, py0, px1, py1))
                    extrema = crop.getextrema()
                    if any(lo != 0 or hi != 0 for lo, hi in extrema):
                        pixels_clean = False
                        break
            except Exception:
                pixels_clean = False

    results.append(
        CheckResult(
            check_id="pikepdf_decoded_mask_pixels",
            passed=pixels_clean,
            detail_code="OK" if pixels_clean else "MASK_PIXEL_LEAK",
        )
    )
    if canaries:
        results.append(
            CheckResult(
                check_id="decompressed_stream_canary_absent",
                passed=(not decompressed_canary_hit),
                detail_code="OK" if not decompressed_canary_hit else "CANARY_IN_STREAM",
            )
        )
    return results


def _check_poppler_independent(
    pdf_path: Path,
    page_records: list[SanitizedPageRecord],
    dpi: int,
    limits: ResourceLimits,
    *,
    allow_degraded_verifier: bool = False,
) -> tuple[list[CheckResult], bool, bool]:
    """Run Poppler CLI tools (pdfinfo, pdftotext, pdftoppm) as an independent third stack."""
    pdfinfo_bin = shutil.which("pdfinfo")
    pdftotext_bin = shutil.which("pdftotext")
    pdftoppm_bin = shutil.which("pdftoppm")
    if not (pdfinfo_bin and pdftotext_bin and pdftoppm_bin):
        return (
            [
                CheckResult(
                    "poppler_independent_suite",
                    allow_degraded_verifier,
                    "DEGRADED_TOOL_UNAVAILABLE"
                    if allow_degraded_verifier
                    else "POPPLER_UNAVAILABLE_FAIL_CLOSED",
                )
            ],
            False,
            False,
        )

    results: list[CheckResult] = []
    disagreement = False

    with private_workdir("sredact_verify_") as wdir:
        # 1. pdfinfo check
        info_proc = run_isolated_subprocess([pdfinfo_bin, str(pdf_path)], cwd=wdir, limits=limits)
        if info_proc.returncode != 0:
            results.append(CheckResult("poppler_pdfinfo", False, "PDFINFO_FAILED"))
            return results, True, True
        info_text = info_proc.stdout.decode("utf-8", errors="replace")
        pages_line = [ln for ln in info_text.splitlines() if ln.startswith("Pages:")]
        poppler_pages = int(pages_line[0].split(":")[1].strip()) if pages_line else -1
        if poppler_pages != len(page_records):
            disagreement = True
            results.append(CheckResult("poppler_page_count", False, f"POPPLER_PAGES_{poppler_pages}"))
        else:
            results.append(CheckResult("poppler_page_count", True, "OK"))

        # 2. pdftotext check
        txt_proc = run_isolated_subprocess([pdftotext_bin, str(pdf_path), "-"], cwd=wdir, limits=limits)
        if txt_proc.returncode != 0:
            results.append(CheckResult("poppler_zero_text", False, "PDFTOTEXT_FAILED"))
            return results, True, True
        extracted = txt_proc.stdout.decode("utf-8", errors="replace").strip()
        if extracted:
            disagreement = True
            results.append(CheckResult("poppler_zero_text", False, f"TEXT_LEN_{len(extracted)}"))
        else:
            results.append(CheckResult("poppler_zero_text", True, "OK"))

        # 3. pdftoppm decoded region pixel check
        prefix = wdir / "poppler_page"
        ppm_proc = run_isolated_subprocess(
            [pdftoppm_bin, "-r", str(dpi), "-png", str(pdf_path), str(prefix)],
            cwd=wdir,
            limits=limits,
        )
        if ppm_proc.returncode != 0:
            results.append(CheckResult("poppler_raster_pixels", False, "PDFTOPPM_FAILED"))
            return results, True, True

        png_files = sorted(wdir.glob("poppler_page-*.png"))
        if len(png_files) != len(page_records):
            disagreement = True
            results.append(CheckResult("poppler_raster_pixels", False, "RENDER_PAGE_MISMATCH"))
        else:
            raster_ok = True
            for png_file, rec in zip(png_files, page_records, strict=True):
                with Image.open(png_file) as r_img:
                    rgb = r_img.convert("RGB")
                rw, rh = rgb.size
                sx = rw / rec.width_px
                sy = rh / rec.height_px
                for px0, py0, px1, py1 in rec.burned_pixel_rects:
                    # Inset by 1px in Poppler space to avoid 1px raster rounding edge
                    ix0 = min(rw - 1, max(0, round(px0 * sx) + 1))
                    iy0 = min(rh - 1, max(0, round(py0 * sy) + 1))
                    ix1 = max(ix0 + 1, min(rw, round(px1 * sx) - 1))
                    iy1 = max(iy0 + 1, min(rh, round(py1 * sy) - 1))
                    if (px1 - px0) >= 4 and (py1 - py0) >= 4:
                        crop = rgb.crop((ix0, iy0, ix1, iy1))
                        extrema = crop.getextrema()
                        if any(hi > 4 for _, hi in extrema):
                            raster_ok = False
                            disagreement = True
                            break
            results.append(
                CheckResult(
                    check_id="poppler_raster_pixels",
                    passed=raster_ok,
                    detail_code="OK" if raster_ok else "POPPLER_MASK_PIXEL_MISMATCH",
                )
            )

    return results, True, disagreement


def verify_sanitized_pdf(
    output_pdf_path: Path,
    expected_pages: list[PageGeometry],
    page_records: list[SanitizedPageRecord],
    *,
    dpi: int = 200,
    canaries: list[str] | None = None,
    limits: ResourceLimits = DEFAULT_LIMITS,
    allow_degraded_verifier: bool = False,
) -> VerificationReport:
    """Run independent multi-stack verification on a sanitized output PDF. Fail closed."""
    checks: list[CheckResult] = []
    checks.extend(_check_pypdf_structure(output_pdf_path, expected_pages, canaries))
    checks.extend(_check_pikepdf_decoded_pixels(output_pdf_path, page_records, canaries))
    poppler_checks, poppler_avail, disagreement = _check_poppler_independent(
        output_pdf_path,
        page_records,
        dpi,
        limits,
        allow_degraded_verifier=allow_degraded_verifier,
    )
    checks.extend(poppler_checks)

    all_passed = all(c.passed for c in checks) and not disagreement
    return VerificationReport(
        passed=all_passed,
        checks=checks,
        poppler_available=poppler_avail,
        disagreement_detected=disagreement,
    )


def verify_standalone_pdf(
    output_pdf_path: Path,
    expected_pages: list[PageGeometry],
    *,
    accepted_masks: dict[int, list[tuple[float, float, float, float]]] | None = None,
    dpi: int = 150,
    canaries: list[str] | None = None,
    limits: ResourceLimits = DEFAULT_LIMITS,
    allow_degraded_verifier: bool = False,
) -> VerificationReport:
    """Verify structural hygiene, zero text, canary absence, and optional mask pixels on an exported PDF."""
    from core.geometry import normalized_to_pixel_rect

    checks = _check_pypdf_structure(output_pdf_path, expected_pages, canaries)
    page_records: list[SanitizedPageRecord] = []

    try:
        with pikepdf.open(output_pdf_path) as pdf:
            for idx, exp in enumerate(expected_pages):
                w_px, h_px = 1, 1
                if idx < len(pdf.pages):
                    xobjs = pdf.pages[idx].get("/Resources", {}).get("/XObject", {})
                    if len(xobjs) == 1:
                        img_obj = next(iter(xobjs.values()))
                        w_px = int(img_obj.get("/Width", 1))
                        h_px = int(img_obj.get("/Height", 1))
                rects: list[tuple[int, int, int, int]] = []
                if accepted_masks and w_px > 1 and h_px > 1:
                    for norm_box in accepted_masks.get(idx, []):
                        rects.append(normalized_to_pixel_rect(norm_box, w_px, h_px, pad_px=0))
                page_records.append(
                    SanitizedPageRecord(
                        page_index=exp.page_index,
                        width_px=w_px,
                        height_px=h_px,
                        width_pt=exp.display_width_pt,
                        height_pt=exp.display_height_pt,
                        burned_pixel_rects=rects,
                    )
                )
    except Exception:
        page_records = [
            SanitizedPageRecord(
                page_index=p.page_index,
                width_px=1,
                height_px=1,
                width_pt=p.display_width_pt,
                height_pt=p.display_height_pt,
                burned_pixel_rects=[],
            )
            for p in expected_pages
        ]

    if accepted_masks is not None:
        checks.extend(_check_pikepdf_decoded_pixels(output_pdf_path, page_records, canaries))

    poppler_checks, poppler_avail, disagreement = _check_poppler_independent(
        output_pdf_path,
        page_records,
        dpi=dpi,
        limits=limits,
        allow_degraded_verifier=allow_degraded_verifier,
    )
    checks.extend(poppler_checks)
    return VerificationReport(
        passed=all(c.passed for c in checks) and not disagreement,
        checks=checks,
        poppler_available=poppler_avail,
        disagreement_detected=disagreement,
    )


def verify_sanitized_image(
    output_image_path: Path,
    record: SanitizedPageRecord,
    output_format: str,
    *,
    canaries: list[str] | None = None,
) -> VerificationReport:
    """Verify sanitized PNG/JPEG image has zero metadata chunks, masked pixels, and no canaries."""
    checks: list[CheckResult] = []
    if canaries:
        raw_bytes = output_image_path.read_bytes()
        hit = any(c.encode("utf-8") in raw_bytes for c in canaries)
        checks.append(
            CheckResult(
                check_id="raw_bytes_canary_absent",
                passed=(not hit),
                detail_code="OK" if not hit else "CANARY_FOUND_IN_BYTES",
            )
        )
    with Image.open(output_image_path) as img:
        info_keys = [k for k in img.info if k not in ("jfif", "jfif_version", "jfif_unit", "jfif_density")]
        meta_ok = len(info_keys) == 0
        checks.append(
            CheckResult(
                check_id="image_metadata_absent",
                passed=meta_ok,
                detail_code="OK" if meta_ok else f"META_KEYS_{','.join(info_keys)}",
            )
        )
        rgb = img.convert("RGB")
        dim_ok = rgb.size == (record.width_px, record.height_px)
        checks.append(CheckResult("image_dimensions_match", dim_ok, "OK" if dim_ok else "DIM_MISMATCH"))
        max_allowed = 0 if output_format == "png" else 12
        pixels_ok = True
        for px0, py0, px1, py1 in record.burned_pixel_rects:
            # For lossy JPEG, check 2px interior if large enough to tolerate edge DCT ringing
            if output_format == "jpeg" and (px1 - px0) >= 6 and (py1 - py0) >= 6:
                crop = rgb.crop((px0 + 2, py0 + 2, px1 - 2, py1 - 2))
            else:
                crop = rgb.crop((px0, py0, px1, py1))
            extrema = crop.getextrema()
            if any(hi > max_allowed for _, hi in extrema):
                pixels_ok = False
                break
        checks.append(
            CheckResult(
                check_id="image_masked_pixels_clean",
                passed=pixels_ok,
                detail_code="OK" if pixels_ok else "MASK_PIXEL_LEAK",
            )
        )
    return VerificationReport(
        passed=all(c.passed for c in checks),
        checks=checks,
        poppler_available=False,
        disagreement_detected=False,
    )
