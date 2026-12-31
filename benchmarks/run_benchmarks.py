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
from PIL import Image, ImageDraw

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
