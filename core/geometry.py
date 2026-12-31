"""Coordinate transformations between PDF user space, displayed normalized boxes, and pixels."""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.errors import ErrorCode, RedactionError


@dataclass(frozen=True)
class PageGeometry:
    """Authoritative geometry metadata for a single PDF page."""

    page_index: int
    media_box: tuple[float, float, float, float]
    crop_box: tuple[float, float, float, float]
    rotation: int  # 0, 90, 180, 270

    @property
    def unrotated_width_pt(self) -> float:
        return self.crop_box[2] - self.crop_box[0]

    @property
    def unrotated_height_pt(self) -> float:
        return self.crop_box[3] - self.crop_box[1]

    @property
    def display_width_pt(self) -> float:
        if self.rotation in (90, 270):
            return self.unrotated_height_pt
        return self.unrotated_width_pt

    @property
    def display_height_pt(self) -> float:
        if self.rotation in (90, 270):
            return self.unrotated_width_pt
        return self.unrotated_height_pt


def intersect_boxes(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """Return canonical sorted intersection of two [x0, y0, x1, y1] boxes."""
    ax0, ay0, ax1, ay1 = min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])
    bx0, by0, bx1, by1 = min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])
    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax1, bx1)
    iy1 = min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        raise RedactionError(
            ErrorCode.MALFORMED_PDF,
            "Invalid empty CropBox/MediaBox intersection",
        )
    return (ix0, iy0, ix1, iy1)


def normalize_rotation(rot: int) -> int:
    """Normalize PDF page /Rotate angle to {0, 90, 180, 270}."""
    r = int(rot) % 360
    if r not in (0, 90, 180, 270):
        raise RedactionError(
            ErrorCode.MALFORMED_PDF,
            f"Unsupported PDF page rotation: {rot}",
        )
    return r


def _pdf_point_to_display_norm(
    x: float,
    y: float,
    crop_box: tuple[float, float, float, float],
    rotation: int,
) -> tuple[float, float]:
    cx0, cy0, cx1, cy1 = crop_box
    w = cx1 - cx0
    h = cy1 - cy0
    if w <= 0 or h <= 0:
        raise RedactionError(ErrorCode.MALFORMED_PDF, "Non-positive CropBox dimensions")
    u = (x - cx0) / w
    v = (y - cy0) / h
    if rotation == 0:
        return (u, 1.0 - v)
    if rotation == 90:
        return (v, u)
    if rotation == 180:
        return (1.0 - u, v)
    if rotation == 270:
        return (1.0 - v, 1.0 - u)
    raise RedactionError(ErrorCode.MALFORMED_PDF, f"Invalid rotation {rotation}")


def pdf_rect_to_normalized_display(
    rect: tuple[float, float, float, float],
    geom: PageGeometry,
) -> tuple[float, float, float, float] | None:
    """Convert raw PDF user-space rect [x0, y0, x1, y1] to clamped normalized display rect.

    Returns None if the rectangle falls completely outside the visible CropBox.
    """
    rx0, ry0, rx1, ry1 = (
        min(rect[0], rect[2]),
        min(rect[1], rect[3]),
        max(rect[0], rect[2]),
        max(rect[1], rect[3]),
    )
    pts = [
        _pdf_point_to_display_norm(rx0, ry0, geom.crop_box, geom.rotation),
        _pdf_point_to_display_norm(rx1, ry1, geom.crop_box, geom.rotation),
        _pdf_point_to_display_norm(rx0, ry1, geom.crop_box, geom.rotation),
        _pdf_point_to_display_norm(rx1, ry0, geom.crop_box, geom.rotation),
    ]
    nx0 = max(0.0, min(p[0] for p in pts))
    ny0 = max(0.0, min(p[1] for p in pts))
    nx1 = min(1.0, max(p[0] for p in pts))
    ny1 = min(1.0, max(p[1] for p in pts))
    if nx1 <= nx0 or ny1 <= ny0:
        return None
    return (nx0, ny0, nx1, ny1)


def pdfminer_rect_to_normalized_display(
    rect: tuple[float, float, float, float],
    geom: PageGeometry,
) -> tuple[float, float, float, float] | None:
    """Convert pdfminer.six bbox (already rotated to display bottom-left MediaBox space) to display norm."""
    mx0, my0, mx1, my1 = (
        min(geom.media_box[0], geom.media_box[2]),
        min(geom.media_box[1], geom.media_box[3]),
        max(geom.media_box[0], geom.media_box[2]),
        max(geom.media_box[1], geom.media_box[3]),
    )
    cx0, cy0, cx1, cy1 = geom.crop_box
    mw = mx1 - mx0
    mh = my1 - my0
    if mw <= 0 or mh <= 0:
        raise RedactionError(ErrorCode.MALFORMED_PDF, "Non-positive MediaBox dimensions")

    # Compute the CropBox inside pdfminer's already-rotated display bottom-left MediaBox space
    if geom.rotation == 0:
        dcx0, dcy0, dcx1, dcy1 = cx0 - mx0, cy0 - my0, cx1 - mx0, cy1 - my0
    elif geom.rotation == 90:
        dcx0, dcx1 = cy0 - my0, cy1 - my0
        dcy0, dcy1 = mx1 - cx1, mx1 - cx0
    elif geom.rotation == 180:
        dcx0, dcx1 = mx1 - cx1, mx1 - cx0
        dcy0, dcy1 = my1 - cy1, my1 - cy0
    elif geom.rotation == 270:
        dcx0, dcx1 = my1 - cy1, my1 - cy0
        dcy0, dcy1 = cx0 - mx0, cx1 - mx0
    else:
        raise RedactionError(ErrorCode.MALFORMED_PDF, f"Invalid rotation {geom.rotation}")

    dw = dcx1 - dcx0
    dh = dcy1 - dcy0
    if dw <= 0 or dh <= 0:
        raise RedactionError(ErrorCode.MALFORMED_PDF, "Non-positive rotated CropBox dimensions")

    rx0, ry0, rx1, ry1 = (
        min(rect[0], rect[2]),
        min(rect[1], rect[3]),
        max(rect[0], rect[2]),
        max(rect[1], rect[3]),
    )
    nx0 = max(0.0, min(1.0, (rx0 - dcx0) / dw))
    nx1 = max(0.0, min(1.0, (rx1 - dcx0) / dw))
    # pdfminer origin is bottom-left; display normalized origin is top-left
    ny0 = max(0.0, min(1.0, 1.0 - (ry1 - dcy0) / dh))
    ny1 = max(0.0, min(1.0, 1.0 - (ry0 - dcy0) / dh))
    if nx1 <= nx0 or ny1 <= ny0:
        return None
    return (nx0, ny0, nx1, ny1)


def normalized_to_pixel_rect(
    norm_bbox: tuple[float, float, float, float],
    width_px: int,
    height_px: int,
    *,
    pad_px: int = 0,
) -> tuple[int, int, int, int]:
    """Convert normalized display bbox [nx0, ny0, nx1, ny1] to half-open pixel rect [px0, py0, px1, py1).

    Expands outward (floor on min, ceil on max) plus optional pad_px >= 0 so anti-aliased edge pixels
    are fully covered, then clamps to [0, width_px] x [0, height_px].
    """
    if pad_px < 0 or pad_px > 64:
        raise RedactionError(
            ErrorCode.INVALID_PLAN,
            f"pad_px must be within [0, 64], got {pad_px}",
        )
    if width_px <= 0 or height_px <= 0:
        raise RedactionError(ErrorCode.INVALID_PLAN, "Pixel dimensions must be positive")
    x0, y0, x1, y1 = norm_bbox
    sx0, sx1 = min(x0, x1), max(x0, x1)
    sy0, sy1 = min(y0, y1), max(y0, y1)
    # Clamp normalized input to [0, 1]
    sx0 = max(0.0, min(1.0, sx0))
    sx1 = max(0.0, min(1.0, sx1))
    sy0 = max(0.0, min(1.0, sy0))
    sy1 = max(0.0, min(1.0, sy1))
    if sx1 <= sx0 or sy1 <= sy0:
        raise RedactionError(ErrorCode.INVALID_PLAN, "Degenerate empty redaction box")

    px0 = max(0, math.floor(sx0 * width_px) - pad_px)
    py0 = max(0, math.floor(sy0 * height_px) - pad_px)
    px1 = min(width_px, math.ceil(sx1 * width_px) + pad_px)
    py1 = min(height_px, math.ceil(sy1 * height_px) + pad_px)
    if px1 <= px0:
        px1 = min(width_px, px0 + 1)
    if py1 <= py0:
        py1 = min(height_px, py0 + 1)
    return (px0, py0, px1, py1)


def region_bbox_to_normalized(
    bbox: tuple[float, float, float, float],
    coord_space: str,
    geom: PageGeometry,
) -> tuple[float, float, float, float]:
    """Normalize a plan region bbox into display normalized_top_left space."""
    if coord_space == "normalized_top_left":
        x0, y0, x1, y1 = bbox
        nx0, nx1 = max(0.0, min(x0, x1)), min(1.0, max(x0, x1))
        ny0, ny1 = max(0.0, min(y0, y1)), min(1.0, max(y0, y1))
        if nx1 <= nx0 or ny1 <= ny0:
            raise RedactionError(ErrorCode.INVALID_PLAN, "Normalized bbox has zero area inside page")
        return (nx0, ny0, nx1, ny1)
    if coord_space == "pdf_points_media":
        res = pdf_rect_to_normalized_display(bbox, geom)
        if res is None:
            raise RedactionError(
                ErrorCode.INVALID_PLAN,
                "PDF point bbox lies outside page CropBox",
            )
        return res
    raise RedactionError(ErrorCode.INVALID_PLAN, f"Unknown coord_space: {coord_space}")
