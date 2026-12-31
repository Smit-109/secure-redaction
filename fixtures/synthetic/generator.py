"""Reproducible synthetic PDF and image adversarial fixture generator (A24).

All fixtures use synthetic non-real values and deterministic outputs.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

CANARY_TEXT = "CANARY_SECRET_ALPHA_991"
CANARY_EMAIL = "alice.canary@example.invalid"
CANARY_PHONE = "+1-555-0199"
CANARY_META = "CANARY_META_SECRET_77"
CANARY_ATTACH = "CANARY_ATTACHMENT_BYTES_88"
CANARY_ANNOT = "CANARY_ANNOTATION_NOTE_55"
CANARY_FORM = "CANARY_FORM_VALUE_44"
CANARY_JS = "CANARY_JS_PAYLOAD_33"
CANARY_HIST = "CANARY_OLD_REVISION_22"
CANARY_SCAN = "bob.canary@example.invalid"


@dataclass(frozen=True)
class SyntheticCorpus:
    basic_pdf: Path
    basic_canary_pdf_rect: tuple[float, float, float, float]
    hostile_pdf: Path
    rotated_cropped_pdf: Path
    scanned_pdf: Path
    low_conf_scan_pdf: Path
    malformed_pdf: Path
    bad_header_file: Path
    encrypted_pdf: Path
    canary_png: Path


def _add_text_page(
    pdf: pikepdf.Pdf,
    *,
    width: float,
    height: float,
    lines: list[tuple[float, float, str, int]],
    rotation: int = 0,
    crop_box: tuple[float, float, float, float] | None = None,
) -> pikepdf.Page:
    font_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Font"),
            "/Subtype": pikepdf.Name("/Type1"),
            "/BaseFont": pikepdf.Name("/Helvetica"),
        }
    )
    ops = ["BT"]
    for x, y, text, size in lines:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"/F1 {size} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({safe}) Tj")
    ops.append("ET")
    content = pikepdf.Stream(pdf, ("\n".join(ops) + "\n").encode("latin-1"))

    page_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Page"),
            "/MediaBox": pikepdf.Array([0, 0, width, height]),
            "/Resources": pikepdf.Dictionary({"/Font": pikepdf.Dictionary({"/F1": font_dict})}),
            "/Contents": content,
        }
    )
    if crop_box is not None:
        page_dict["/CropBox"] = pikepdf.Array(list(crop_box))
    if rotation != 0:
        page_dict["/Rotate"] = rotation
    pdf.pages.append(pikepdf.Page(page_dict))
    return pdf.pages[-1]


def _make_image_pdf(
    out_path: Path, img: Image.Image, width_pt: float = 612.0, height_pt: float = 792.0
) -> Path:
    rgb = img.convert("RGB")
    pdf = pikepdf.Pdf.new()
    stream = pikepdf.Stream(pdf, zlib.compress(rgb.tobytes(), level=6))
    stream["/Type"] = pikepdf.Name("/XObject")
    stream["/Subtype"] = pikepdf.Name("/Image")
    stream["/Width"] = rgb.width
    stream["/Height"] = rgb.height
    stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
    stream["/BitsPerComponent"] = 8
    stream["/Filter"] = pikepdf.Name("/FlateDecode")
    cstream = pikepdf.Stream(pdf, f"q {width_pt} 0 0 {height_pt} 0 0 cm /Im0 Do Q\n".encode("ascii"))
    pdict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Page"),
            "/MediaBox": pikepdf.Array([0, 0, width_pt, height_pt]),
            "/Resources": pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": stream})}),
            "/Contents": cstream,
        }
    )
    pdf.pages.append(pikepdf.Page(pdict))
    pdf.save(out_path, deterministic_id=True)
    pdf.close()
    return out_path


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        p = Path(candidate)
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def generate_synthetic_corpus(target_dir: Path) -> SyntheticCorpus:
    """Deterministically generate the full synthetic adversarial fixture corpus."""
    target_dir.mkdir(parents=True, exist_ok=True)

    # 1. basic_canary.pdf (Letter 612x792)
    basic_pdf = target_dir / "basic_canary.pdf"
    basic_rect = (68.0, 680.0, 420.0, 735.0)
    with pikepdf.Pdf.new() as pdf:
        _add_text_page(
            pdf,
            width=612.0,
            height=792.0,
            lines=[
                (72.0, 745.0, "PUBLIC HEADER: Synthetic Disclosure Test", 14),
                (72.0, 710.0, f"Confidential ID: {CANARY_TEXT}", 14),
                (72.0, 688.0, f"Contact: {CANARY_EMAIL} / {CANARY_PHONE}", 12),
                (72.0, 620.0, "PUBLIC FOOTER: Unredacted context line.", 12),
            ],
        )
        pdf.save(basic_pdf, deterministic_id=True)

    # 2. hostile_structures.pdf (metadata, attachment, annotation, form, JS, OCG, incremental history)
    hostile_pdf = target_dir / "hostile_structures.pdf"
    with pikepdf.Pdf.new() as pdf:
        page = _add_text_page(
            pdf,
            width=612.0,
            height=792.0,
            lines=[
                (72.0, 700.0, f"Initial revision secret: {CANARY_HIST}", 14),
                (72.0, 650.0, f"Primary canary: {CANARY_TEXT}", 14),
            ],
        )
        pdf.docinfo["/Title"] = CANARY_META
        pdf.docinfo["/Author"] = CANARY_META
        xmp = (
            '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{CANARY_META}</dc:title>"
            "</rdf:Description></rdf:RDF></x:xmpmeta>"
        )
        pdf.Root["/Metadata"] = pikepdf.Stream(pdf, xmp.encode("utf-8"))

        # Annotation
        annot = pdf.make_indirect(
            pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Annot"),
                    "/Subtype": pikepdf.Name("/Text"),
                    "/Rect": pikepdf.Array([70, 600, 90, 620]),
                    "/Contents": CANARY_ANNOT,
                }
            )
        )
        page["/Annots"] = pikepdf.Array([annot])

        # Embedded file attachment
        ef_stream = pdf.make_indirect(pikepdf.Stream(pdf, CANARY_ATTACH.encode("utf-8")))
        filespec = pdf.make_indirect(
            pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Filespec"),
                    "/F": "secret.txt",
                    "/EF": pikepdf.Dictionary({"/F": ef_stream}),
                }
            )
        )
        pdf.Root["/Names"] = pikepdf.Dictionary(
            {
                "/EmbeddedFiles": pikepdf.Dictionary({"/Names": pikepdf.Array(["secret.txt", filespec])}),
                "/JavaScript": pikepdf.Dictionary(
                    {
                        "/Names": pikepdf.Array(
                            [
                                "run",
                                pdf.make_indirect(
                                    pikepdf.Dictionary(
                                        {
                                            "/S": pikepdf.Name("/JavaScript"),
                                            "/JS": f"app.alert('{CANARY_JS}');",
                                        }
                                    )
                                ),
                            ]
                        )
                    }
                ),
            }
        )
        pdf.Root["/OpenAction"] = pikepdf.Dictionary(
            {"/S": pikepdf.Name("/JavaScript"), "/JS": f"var x = '{CANARY_JS}';"}
        )

        # AcroForm
        pdf.Root["/AcroForm"] = pikepdf.Dictionary(
            {
                "/Fields": pikepdf.Array(
                    [
                        pdf.make_indirect(
                            pikepdf.Dictionary(
                                {
                                    "/FT": pikepdf.Name("/Tx"),
                                    "/T": "secret_field",
                                    "/V": CANARY_FORM,
                                }
                            )
                        )
                    ]
                )
            }
        )

        # Optional Content Group layer
        ocg = pdf.make_indirect(pikepdf.Dictionary({"/Type": pikepdf.Name("/OCG"), "/Name": "HiddenLayer"}))
        pdf.Root["/OCProperties"] = pikepdf.Dictionary({"/OCGs": pikepdf.Array([ocg])})

        pdf.save(hostile_pdf, deterministic_id=True)

    # Append an incremental update revision so %%EOF appears twice and old revision contains CANARY_HIST
    with pikepdf.open(hostile_pdf, allow_overwriting_input=True) as pdf2:
        pdf2.docinfo["/Subject"] = "Updated Revision 2"
        pdf2.save(hostile_pdf)

    # 3. rotated_cropped.pdf (4 pages: 0, 90, 180, 270 with non-zero CropBox)
    rotated_pdf = target_dir / "rotated_cropped.pdf"
    with pikepdf.Pdf.new() as pdf:
        for rot in (0, 90, 180, 270):
            # MediaBox 600x800, CropBox [50, 60, 550, 740] (500x680 visible)
            # Canary centered at [180, 340, 420, 400] inside CropBox; public label at [90, 100]
            _add_text_page(
                pdf,
                width=600.0,
                height=800.0,
                crop_box=(50.0, 60.0, 550.0, 740.0),
                rotation=rot,
                lines=[
                    (190.0, 365.0, f"ROT_{rot}_{CANARY_TEXT}", 14),
                    (80.0, 100.0, f"PUBLIC_ROT_{rot}", 12),
                ],
            )
        pdf.save(rotated_pdf, deterministic_id=True)

    # 4. scanned_canary.pdf (1275x1650 @ 150 DPI crisp synthetic scan)
    scanned_pdf = target_dir / "scanned_canary.pdf"
    scan_img = Image.new("RGB", (1275, 1650), (255, 255, 255))
    draw = ImageDraw.Draw(scan_img)
    f_big = _load_font(34)
    f_med = _load_font(28)
    draw.text((120, 180), "SYNTHETIC SCANNED RECORD", fill=(20, 20, 20), font=f_big)
    draw.text((120, 300), f"Email: {CANARY_SCAN}", fill=(0, 0, 0), font=f_med)
    draw.text((120, 370), f"Phone: {CANARY_PHONE}", fill=(0, 0, 0), font=f_med)
    draw.text((120, 500), "Public notes: synthetic benign text.", fill=(30, 30, 30), font=f_med)
    _make_image_pdf(scanned_pdf, scan_img)

    # 5. low_conf_scan.pdf (blank / ultra-low-contrast noisy scan for A10)
    low_conf_pdf = target_dir / "low_conf_scan.pdf"
    low_img = Image.new("RGB", (1000, 1300), (240, 240, 240))
    ldraw = ImageDraw.Draw(low_img)
    ldraw.text((100, 200), "faint unreadable scan 123", fill=(235, 235, 235), font=_load_font(12))
    _make_image_pdf(low_conf_pdf, low_img)

    # 6. malformed, bad header, encrypted
    malformed_pdf = target_dir / "malformed_truncated.pdf"
    malformed_pdf.write_bytes(b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog /Broken")

    bad_header = target_dir / "malformed_bad_header.bin"
    bad_header.write_bytes(b"NOT_A_PDF_OR_IMAGE_HEADER_000000")

    encrypted_pdf = target_dir / "encrypted_canary.pdf"
    with pikepdf.Pdf.new() as pdf:
        _add_text_page(pdf, width=612.0, height=792.0, lines=[(72.0, 700.0, CANARY_TEXT, 14)])
        pdf.save(
            encrypted_pdf,
            encryption=pikepdf.Encryption(owner="owner-pw", user="user-pw", R=6),
            static_id=True,
        )

    # 7. canary_image.png with PNG tEXt metadata
    canary_png = target_dir / "canary_image.png"
    p_img = Image.new("RGB", (900, 500), (255, 255, 255))
    p_draw = ImageDraw.Draw(p_img)
    p_draw.text((60, 80), "PUBLIC IMAGE HEADER", fill=(0, 0, 0), font=_load_font(24))
    p_draw.text((60, 200), f"SECRET: {CANARY_EMAIL}", fill=(0, 0, 0), font=_load_font(26))
    png_meta = PngImagePlugin.PngInfo()
    png_meta.add_text("Author", CANARY_META)
    png_meta.add_text("Comment", CANARY_TEXT)
    p_img.save(canary_png, format="PNG", pnginfo=png_meta)

    return SyntheticCorpus(
        basic_pdf=basic_pdf,
        basic_canary_pdf_rect=basic_rect,
        hostile_pdf=hostile_pdf,
        rotated_cropped_pdf=rotated_pdf,
        scanned_pdf=scanned_pdf,
        low_conf_scan_pdf=low_conf_pdf,
        malformed_pdf=malformed_pdf,
        bad_header_file=bad_header,
        encrypted_pdf=encrypted_pdf,
        canary_png=canary_png,
    )
