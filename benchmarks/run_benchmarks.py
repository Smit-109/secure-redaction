"""Reproducible benchmark suite measuring actual latency, peak RSS, size, and visual fidelity."""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import statistics
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

import numpy as np
import pikepdf
from PIL import Image, ImageDraw, ImageFont

from core import __version__
from core.detect import detect_sensitive_regions
from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.plan import PlanRegion, RedactionPlan
from core.render import render_document_pages


def _generate_born_digital_pdf(path: Path, pages: int) -> None:
    font_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Font"),
            "/Subtype": pikepdf.Name("/Type1"),
            "/BaseFont": pikepdf.Name("/Helvetica"),
        }
    )
    with pikepdf.Pdf.new() as pdf:
        for i in range(pages):
            ops = [
                "BT",
                f"/F1 12 Tf 1 0 0 1 72 720 Tm (Synthetic Benchmark Page {i + 1}) Tj",
                f"/F1 12 Tf 1 0 0 1 72 690 Tm (Contact: user{i}@example.invalid) Tj",
                "/F1 12 Tf 1 0 0 1 72 640 Tm (Unredacted public context paragraph.) Tj",
                "ET",
            ]
            cstream = pikepdf.Stream(pdf, ("\n".join(ops) + "\n").encode("ascii"))
            pdict = pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Page"),
                    "/MediaBox": pikepdf.Array([0, 0, 612, 792]),
                    "/Resources": pikepdf.Dictionary({"/Font": pikepdf.Dictionary({"/F1": font_dict})}),
                    "/Contents": cstream,
                }
            )
            pdf.pages.append(pikepdf.Page(pdict))
        pdf.save(path, deterministic_id=True)


def _generate_scanned_pdf(path: Path, pages: int) -> None:
    img = Image.new("RGB", (1275, 1650), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((100, 150), "SCANNED BENCHMARK CONTACT: scan@example.invalid", fill=(0, 0, 0))
    draw.text((100, 260), "PUBLIC CONTEXT LINE", fill=(20, 20, 20))
    raw = zlib.compress(img.tobytes(), level=6)
    with pikepdf.Pdf.new() as pdf:
        for _ in range(pages):
            stream = pikepdf.Stream(pdf, raw)
            stream["/Type"] = pikepdf.Name("/XObject")
            stream["/Subtype"] = pikepdf.Name("/Image")
            stream["/Width"] = img.width
            stream["/Height"] = img.height
            stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
            stream["/BitsPerComponent"] = 8
            stream["/Filter"] = pikepdf.Name("/FlateDecode")
            cstream = pikepdf.Stream(pdf, b"q 612 0 0 792 0 0 cm /Im0 Do Q\n")
            pdict = pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/Page"),
                    "/MediaBox": pikepdf.Array([0, 0, 612, 792]),
                    "/Resources": pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": stream})}),
                    "/Contents": cstream,
                }
            )
            pdf.pages.append(pikepdf.Page(pdict))
        pdf.save(path, deterministic_id=True)


def _visual_fidelity_outside_mask(
    src_png: Path, out_png: Path, mask_norm: tuple[float, float, float, float]
) -> float:
    with Image.open(src_png) as a, Image.open(out_png) as b:
        arr_a = np.asarray(a.convert("RGB"), dtype=np.int16)
        arr_b = np.asarray(b.convert("RGB").resize(a.size), dtype=np.int16)
    h, w, _ = arr_a.shape
    mask = np.ones((h, w), dtype=bool)
    x0, y0, x1, y1 = mask_norm
    mask[int(y0 * h) : int(y1 * h) + 2, int(x0 * w) : int(x1 * w) + 2] = False
    diff = np.abs(arr_a[mask] - arr_b[mask])
    return float(np.mean(diff == 0))


def _evaluate_labeled_detection(tmp: Path) -> list[dict[str, Any]]:
    """Measure detection precision and recall separately by subgroup and entity (no aggregate hiding)."""
    ground_truth: dict[str, str] = {
        "email": "bench.user@example.invalid",
        "phone": "+1-555-0148",
        "government_id": "123-45-6789",
        "ip_address": "192.0.2.42",
    }
    subgroups: list[tuple[str, Path]] = []

    # 1. Born-digital PDF
    bd_pdf = tmp / "det_born_digital.pdf"
    font_dict = pikepdf.Dictionary(
        {
            "/Type": pikepdf.Name("/Font"),
            "/Subtype": pikepdf.Name("/Type1"),
            "/BaseFont": pikepdf.Name("/Helvetica"),
        }
    )
    with pikepdf.Pdf.new() as pdf:
        ops = [
            "BT",
            f"/F1 12 Tf 1 0 0 1 72 700 Tm (Email: {ground_truth['email']}) Tj",
            f"/F1 12 Tf 1 0 0 1 72 670 Tm (Phone: {ground_truth['phone']}) Tj",
            f"/F1 12 Tf 1 0 0 1 72 640 Tm (ID: {ground_truth['government_id']}) Tj",
            f"/F1 12 Tf 1 0 0 1 72 610 Tm (IP: {ground_truth['ip_address']}) Tj",
            "/F1 12 Tf 1 0 0 1 72 560 Tm (Public benign text line 2026.) Tj",
            "ET",
        ]
        cstream = pikepdf.Stream(pdf, ("\n".join(ops) + "\n").encode("ascii"))
        pdf.pages.append(
            pikepdf.Page(
                pikepdf.Dictionary(
                    {
                        "/Type": pikepdf.Name("/Page"),
                        "/MediaBox": pikepdf.Array([0, 0, 612, 792]),
                        "/Resources": pikepdf.Dictionary({"/Font": pikepdf.Dictionary({"/F1": font_dict})}),
                        "/Contents": cstream,
                    }
                )
            )
        )
        pdf.save(bd_pdf, deterministic_id=True)
    subgroups.append(("born_digital", bd_pdf))

    # 2. Clean scanned PDF & 3. Low-contrast degraded scan
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 28) if font_path.exists() else ImageFont.load_default()
    for label, bg, fg in [
        ("clean_scan", (255, 255, 255), (0, 0, 0)),
        ("low_contrast_scan", (230, 230, 230), (195, 195, 195)),
    ]:
        im = Image.new("RGB", (1275, 1650), bg)
        dr = ImageDraw.Draw(im)
        dr.text((100, 160), f"Email: {ground_truth['email']}", fill=fg, font=font)
        dr.text((100, 240), f"Phone: {ground_truth['phone']}", fill=fg, font=font)
        dr.text((100, 320), f"ID: {ground_truth['government_id']}", fill=fg, font=font)
        dr.text((100, 400), f"IP: {ground_truth['ip_address']}", fill=fg, font=font)
        dr.text((100, 520), "Public benign text line 2026.", fill=fg, font=font)
        sc_pdf = tmp / f"det_{label}.pdf"
        with pikepdf.Pdf.new() as pdf:
            st = pikepdf.Stream(pdf, zlib.compress(im.tobytes(), level=6))
            st["/Type"] = pikepdf.Name("/XObject")
            st["/Subtype"] = pikepdf.Name("/Image")
            st["/Width"] = im.width
            st["/Height"] = im.height
            st["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
            st["/BitsPerComponent"] = 8
            st["/Filter"] = pikepdf.Name("/FlateDecode")
            cs = pikepdf.Stream(pdf, b"q 612 0 0 792 0 0 cm /Im0 Do Q\n")
            pdf.pages.append(
                pikepdf.Page(
                    pikepdf.Dictionary(
                        {
                            "/Type": pikepdf.Name("/Page"),
                            "/MediaBox": pikepdf.Array([0, 0, 612, 792]),
                            "/Resources": pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": st})}),
                            "/Contents": cs,
                        }
                    )
                )
            )
            pdf.save(sc_pdf, deterministic_id=True)
        subgroups.append((label, sc_pdf))

    metrics: list[dict[str, Any]] = []
    for subgroup, path in subgroups:
        rep = detect_sensitive_regions(path)
        found_by_cat: dict[str, int] = {}
        for f in rep.findings_payload["findings"]:
            cat = str(f["category"])
            found_by_cat[cat] = found_by_cat.get(cat, 0) + 1
        per_entity: dict[str, dict[str, float | int]] = {}
        for cat in ground_truth:
            tp = 1 if found_by_cat.get(cat, 0) >= 1 else 0
            fp = max(0, found_by_cat.get(cat, 0) - 1)
            fn = 1 - tp
            prec = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
            rec = round(tp / (tp + fn), 4)
            per_entity[cat] = {"tp": tp, "fp": fp, "fn": fn, "precision": prec, "recall": rec}
        metrics.append(
            {
                "subgroup": subgroup,
                "coverage": rep.coverage,
                "per_entity": per_entity,
            }
        )
    return metrics


def run_benchmark_suite(page_counts: list[int], dpi: int = 150, repeats: int = 2) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="sredact_bench_") as td:
        tmp = Path(td)
        for kind in ("born_digital", "scanned"):
            for pages in page_counts:
                src = tmp / f"{kind}_{pages}p.pdf"
                if kind == "born_digital":
                    _generate_born_digital_pdf(src, pages)
                else:
                    _generate_scanned_pdf(src, pages)

                preview_latencies: list[float] = []
                export_latencies: list[float] = []
                out_sizes: list[int] = []
                fidelity_outside_mask = None

                info = inspect_document(src)
                regions = [
                    PlanRegion(
                        region_id=f"r-{p}",
                        page_index=p,
                        coord_space="normalized_top_left",
                        bbox=[0.08, 0.08, 0.75, 0.16],
                        source_type="manual",
                        status="accepted",
                    )
                    for p in range(pages)
                ]
                plan = RedactionPlan.create_for_document(info, regions, render_dpi=dpi)

                for rep_idx in range(repeats):
                    t0 = time.perf_counter()
                    prev_dir = tmp / f"prev_{kind}_{pages}_{rep_idx}"
                    rendered_src = render_document_pages(src, "pdf", prev_dir, dpi=dpi)
                    t1 = time.perf_counter()
                    preview_latencies.append(round(t1 - t0, 4))

                    out_pdf = tmp / f"out_{kind}_{pages}_{rep_idx}.pdf"
                    t2 = time.perf_counter()
                    execute_redaction_job(src, plan, out_pdf)
                    t3 = time.perf_counter()
                    export_latencies.append(round(t3 - t2, 4))
                    out_sizes.append(out_pdf.stat().st_size)

                    if rep_idx == 0 and pages <= 10:
                        out_prev = tmp / f"out_prev_{kind}_{pages}"
                        rendered_out = render_document_pages(
                            out_pdf, "pdf", out_prev, dpi=dpi, page_indices=[0]
                        )
                        fidelity_outside_mask = round(
                            _visual_fidelity_outside_mask(
                                Path(str(rendered_src[0]["image_path"])),
                                Path(str(rendered_out[0]["image_path"])),
                                (0.08, 0.08, 0.75, 0.16),
                            ),
                            4,
                        )

                ocr_sample = None
                if kind == "scanned" and pages == 1:
                    t_ocr0 = time.perf_counter()
                    det = detect_sensitive_regions(src)
                    ocr_sample = {
                        "ocr_detect_sec": round(time.perf_counter() - t_ocr0, 4),
                        "coverage": det.coverage,
                        "findings_count": len(det.findings_payload["findings"]),
                    }

                results.append(
                    {
                        "kind": kind,
                        "pages": pages,
                        "dpi": dpi,
                        "source_bytes": src.stat().st_size,
                        "output_bytes_mean": int(statistics.mean(out_sizes)),
                        "preview_p50_sec": round(statistics.median(preview_latencies), 4),
                        "preview_max_sec": max(preview_latencies),
                        "export_p50_sec": round(statistics.median(export_latencies), 4),
                        "export_max_sec": max(export_latencies),
                        "exact_pixel_fidelity_outside_mask": fidelity_outside_mask,
                        "ocr_sample": ocr_sample,
                    }
                )

    detection_quality = []
    with tempfile.TemporaryDirectory(prefix="sredact_det_bench_") as dtd:
        detection_quality = _evaluate_labeled_detection(Path(dtd))

    peak_rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "version": __version__,
        "hardware": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
        },
        "peak_self_rss_kb": peak_rss_kb,
        "results": results,
        "detection_quality_by_subgroup": detection_quality,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Secure Redaction synthetic benchmarks.")
    parser.add_argument("--pages", nargs="+", type=int, default=[1, 10])
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    report = run_benchmark_suite(args.pages, dpi=args.dpi, repeats=args.repeats)
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
