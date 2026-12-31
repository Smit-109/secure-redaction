"""High-assurance sanitized raster reconstruction (burns masks into pixels before encoding)."""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image

from core.geometry import PageGeometry, normalized_to_pixel_rect
from core.limits import DEFAULT_LIMITS, ResourceLimits


@dataclass(frozen=True)
class SanitizedPageRecord:
    page_index: int
    width_px: int
    height_px: int
    width_pt: float
    height_pt: float
    burned_pixel_rects: list[tuple[int, int, int, int]]


def burn_masks_on_image(
    image_path: Path,
    norm_masks: list[tuple[float, float, float, float]],
    *,
    pad_px: int = 1,
) -> tuple[Image.Image, list[tuple[int, int, int, int]]]:
    """Open rendered RGB PNG, burn solid black (0,0,0) masks into pixels, and return Image + pixel rects."""
    with Image.open(image_path) as src:
        img = src.convert("RGB")
    w_px, h_px = img.size
    burned: list[tuple[int, int, int, int]] = []
    for norm_box in norm_masks:
        px_rect = normalized_to_pixel_rect(norm_box, w_px, h_px, pad_px=pad_px)
        # Half-open [px0, py0, px1, py1) exact solid black paste
        img.paste((0, 0, 0), px_rect)
        burned.append(px_rect)
    return img, burned


def build_sanitized_raster_pdf(
    rendered_pages: list[dict[str, object]],
    page_geometries: list[PageGeometry],
    accepted_masks: dict[int, list[tuple[float, float, float, float]]],
    output_pdf_path: Path,
    *,
    pad_px: int = 1,
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> list[SanitizedPageRecord]:
    """Reconstruct a brand-new minimal PDF purely from sanitized RGB24 pixel buffers.

    Never copies any object, stream, font, metadata, annotation, form, or attachment from source.
    """
    pdf = pikepdf.Pdf.new()
    records: list[SanitizedPageRecord] = []

    try:
        for page_info in rendered_pages:
            idx = int(page_info["page_index"])  # type: ignore[arg-type]
            img_path = Path(str(page_info["image_path"]))
            geom = page_geometries[idx]
            masks = accepted_masks.get(idx, [])

            img, burned_rects = burn_masks_on_image(img_path, masks, pad_px=pad_px)
            w_px, h_px = img.size
            if w_px * h_px > limits.max_page_pixels:
                raise ValueError("Sanitized image pixels exceed cap")

            raw_rgb = img.tobytes()  # RGB24
            compressed = zlib.compress(raw_rgb, level=6)

            w_pt = round(geom.display_width_pt, 4)
            h_pt = round(geom.display_height_pt, 4)

            img_stream = pikepdf.Stream(pdf, compressed)
            img_stream["/Type"] = pikepdf.Name("/XObject")
            img_stream["/Subtype"] = pikepdf.Name("/Image")
            img_stream["/Width"] = w_px
            img_stream["/Height"] = h_px
            img_stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
            img_stream["/BitsPerComponent"] = 8
            img_stream["/Filter"] = pikepdf.Name("/FlateDecode")

            content_bytes = f"q {w_pt:.4f} 0 0 {h_pt:.4f} 0 0 cm /Im0 Do Q\n".encode("ascii")
            content_stream = pikepdf.Stream(pdf, content_bytes)

            page_dict = pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Page"),
                    "/MediaBox": pikepdf.Array([0, 0, w_pt, h_pt]),
                    "/Resources": pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": img_stream})}),
                    "/Contents": content_stream,
                }
            )
            pdf.pages.append(pikepdf.Page(page_dict))
            records.append(
                SanitizedPageRecord(
                    page_index=idx,
                    width_px=w_px,
                    height_px=h_px,
                    width_pt=w_pt,
                    height_pt=h_pt,
                    burned_pixel_rects=burned_rects,
                )
            )

        # Explicitly ensure no DocInfo or XMP metadata exists on the fresh PDF
        if "/Info" in pdf.trailer:
            del pdf.trailer["/Info"]
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]

        pdf.save(
            output_pdf_path,
            linearize=False,
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
            compress_streams=False,
            deterministic_id=True,
        )
    finally:
        pdf.close()

    return records


def build_sanitized_image(
    rendered_page: dict[str, object],
    accepted_masks: list[tuple[float, float, float, float]],
    output_image_path: Path,
    output_format: str,
    *,
    pad_px: int = 1,
) -> SanitizedPageRecord:
    """Export sanitized PNG or JPEG with all EXIF/ICC/text chunks stripped."""
    img_path = Path(str(rendered_page["image_path"]))
    img, burned_rects = burn_masks_on_image(img_path, accepted_masks, pad_px=pad_px)
    w_px, h_px = img.size

    # Create fresh Image from raw RGB bytes to guarantee zero metadata chunks
    clean = Image.frombytes("RGB", (w_px, h_px), img.tobytes())
    if output_format == "png":
        clean.save(output_image_path, format="PNG", compress_level=6)
    elif output_format == "jpeg":
        # Note: JPEG is lossy, so exact 0,0,0 pixels can shift near mask edges if subsampled;
        # use subsampling=0 and quality=95, and verifier checks threshold accordingly for JPEG.
        clean.save(output_image_path, format="JPEG", quality=95, subsampling=0)
    else:
        raise ValueError(f"Unsupported output image format: {output_format}")

    return SanitizedPageRecord(
        page_index=0,
        width_px=w_px,
        height_px=h_px,
        width_pt=w_px * 72.0 / 200.0,
        height_pt=h_px * 72.0 / 200.0,
        burned_pixel_rects=burned_rects,
    )
