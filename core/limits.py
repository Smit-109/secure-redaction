"""Resource limits and safety caps for untrusted document processing."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceLimits:
    """Bounded resource configuration for parsing, rendering, OCR, and verification."""

    max_file_bytes: int = 100 * 1024 * 1024  # 100 MiB
    max_pages: int = 500
    max_page_width_pt: float = 14400.0  # 200 inches
    max_page_height_pt: float = 14400.0
    max_render_dpi: int = 300
    min_render_dpi: int = 72
    max_page_pixels: int = 40_000_000  # ~40 MP per page prevents decompression bombs
    max_total_pixels: int = 2_000_000_000
    worker_timeout_sec: int = 120
    worker_cpu_sec: int = 90
    worker_memory_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB address space cap
    worker_fsize_bytes: int = 512 * 1024 * 1024  # 512 MiB single file write cap
    max_pdf_objects: int = 500_000
    max_regions_per_page: int = 2000


DEFAULT_LIMITS = ResourceLimits()
