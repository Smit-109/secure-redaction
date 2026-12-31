"""Unit and property tests for coordinate transforms (A07, A08)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.errors import RedactionError
from core.geometry import (
    PageGeometry,
    normalized_to_pixel_rect,
    pdf_rect_to_normalized_display,
    region_bbox_to_normalized,
)


@pytest.mark.unit
def test_rotation_0_and_crop_mapping() -> None:
    geom = PageGeometry(
        page_index=0,
        media_box=(0.0, 0.0, 600.0, 800.0),
        crop_box=(100.0, 100.0, 500.0, 700.0),  # 400 x 600
        rotation=0,
    )
    # Bottom-left quadrant inside crop: [100..300, 100..400] -> norm x:[0, 0.5], y:[0.5, 1.0]
    norm = pdf_rect_to_normalized_display((100.0, 100.0, 300.0, 400.0), geom)
    assert norm is not None
    assert norm == pytest.approx((0.0, 0.5, 0.5, 1.0))


@pytest.mark.unit
def test_rotation_90_180_270_mapping() -> None:
    # Unrotated crop 400x600 at origin
    for rot in (90, 180, 270):
        geom = PageGeometry(
            page_index=0,
            media_box=(0.0, 0.0, 400.0, 600.0),
            crop_box=(0.0, 0.0, 400.0, 600.0),
            rotation=rot,
        )
        # Center rect [100..300, 200..400] stays centered in normalized coords under all 90-deg multiples
        norm = pdf_rect_to_normalized_display((100.0, 200.0, 300.0, 400.0), geom)
        assert norm is not None
        if rot == 180:
            assert norm == pytest.approx((0.25, 1.0 / 3.0, 0.75, 2.0 / 3.0))
        else:
            assert norm == pytest.approx((1.0 / 3.0, 0.25, 2.0 / 3.0, 0.75))


@pytest.mark.unit
def test_outside_cropbox_returns_none() -> None:
    geom = PageGeometry(
        page_index=0,
        media_box=(0.0, 0.0, 600.0, 800.0),
        crop_box=(100.0, 100.0, 500.0, 700.0),
        rotation=0,
    )
    assert pdf_rect_to_normalized_display((10.0, 10.0, 80.0, 80.0), geom) is None


@pytest.mark.unit
def test_pixel_expansion_covers_fractional_boundaries() -> None:
    # Fractional box that touches pixel 10.2..20.1 should cover [10, 21) even with pad=0
    px0, py0, px1, py1 = normalized_to_pixel_rect((0.102, 0.202, 0.201, 0.301), 100, 100, pad_px=0)
    assert px0 == 10
    assert py0 == 20
    assert px1 == 21
    assert py1 == 31


@pytest.mark.unit
@given(
    rot=st.sampled_from([0, 90, 180, 270]),
    cx0=st.floats(min_value=0, max_value=50, allow_nan=False, allow_infinity=False),
    cy0=st.floats(min_value=0, max_value=50, allow_nan=False, allow_infinity=False),
    w=st.floats(min_value=100, max_value=500, allow_nan=False, allow_infinity=False),
    h=st.floats(min_value=100, max_value=500, allow_nan=False, allow_infinity=False),
    fx0=st.floats(min_value=0.05, max_value=0.45, allow_nan=False, allow_infinity=False),
    fy0=st.floats(min_value=0.05, max_value=0.45, allow_nan=False, allow_infinity=False),
    fw=st.floats(min_value=0.05, max_value=0.45, allow_nan=False, allow_infinity=False),
    fh=st.floats(min_value=0.05, max_value=0.45, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_property_normalized_bounds_and_area(
    rot: int,
    cx0: float,
    cy0: float,
    w: float,
    h: float,
    fx0: float,
    fy0: float,
    fw: float,
    fh: float,
) -> None:
    geom = PageGeometry(
        page_index=0,
        media_box=(0.0, 0.0, cx0 + w + 50, cy0 + h + 50),
        crop_box=(cx0, cy0, cx0 + w, cy0 + h),
        rotation=rot,
    )
    rect = (cx0 + fx0 * w, cy0 + fy0 * h, cx0 + (fx0 + fw) * w, cy0 + (fy0 + fh) * h)
    norm = pdf_rect_to_normalized_display(rect, geom)
    assert norm is not None
    nx0, ny0, nx1, ny1 = norm
    assert 0.0 <= nx0 < nx1 <= 1.0
    assert 0.0 <= ny0 < ny1 <= 1.0
    # Area preserved under orthogonal 90-degree rotations
    assert (nx1 - nx0) * (ny1 - ny0) == pytest.approx(fw * fh, rel=1e-6, abs=1e-6)


@pytest.mark.unit
def test_degenerate_region_and_negative_pad_rejected() -> None:
    geom = PageGeometry(0, (0, 0, 100, 100), (0, 0, 100, 100), 0)
    with pytest.raises(RedactionError):
        region_bbox_to_normalized((0.5, 0.5, 0.5, 0.8), "normalized_top_left", geom)
    with pytest.raises(RedactionError):
        normalized_to_pixel_rect((0.1, 0.1, 0.5, 0.5), 1000, 1000, pad_px=-300)
