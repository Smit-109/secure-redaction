export type CoordSpace = "normalized_top_left" | "pdf_points_media";
export type RegionSourceType = "manual" | "text_rule" | "ocr_rule";
export type RegionStatus = "suggested" | "accepted" | "rejected";

export interface PageSummary {
  page_index: number;
  media_box: number[];
  crop_box: number[];
  rotation: number;
  display_width_pt: number;
  display_height_pt: number;
}

export interface DocumentInspection {
  source_sha256: string;
  source_format: "pdf" | "png" | "jpeg";
  size_bytes: number;
  page_count: number;
  pages: PageSummary[];
  is_encrypted: boolean;
  has_attachments: boolean;
  has_annotations: boolean;
  has_forms: boolean;
  has_javascript: boolean;
  has_metadata: boolean;
  warnings: string[];
}

export interface PlanRegion {
  region_id: string;
  page_index: number;
  coord_space: CoordSpace;
  bbox: [number, number, number, number];
  source_type: RegionSourceType;
  category: string;
  confidence: number;
  status: RegionStatus;
  finding_id?: string | null;
}

export interface RedactionPlan {
  schema_version: string;
  plan_id: string;
  created_at: string;
  policy_id: string;
  policy_version: string;
  source_sha256: string;
  source_format: "pdf" | "png" | "jpeg";
  page_count: number;
  render_dpi: number;
  regions: PlanRegion[];
}

export interface DetectionPageInfo {
  page_index: number;
  has_embedded_text: boolean;
  ocr_attempted: boolean;
  ocr_mean_confidence: number | null;
  ocr_low_confidence: boolean;
  warnings: string[];
}

export interface DetectionFinding {
  finding_id: string;
  page_index: number;
  category: string;
  source_type: "text_rule" | "ocr_rule";
  confidence: number;
  coord_space: "normalized_top_left";
  bbox: [number, number, number, number];
  status: RegionStatus;
  preview_redacted: string;
}

export interface DetectionCoverage {
  pages_total: number;
  pages_ocr_attempted: number;
  pages_ocr_low_confidence: number;
  pages_unsupported: number;
}

export interface VerificationCheck {
  check_id: string;
  passed: boolean;
  detail_code: string;
}

export interface RedactResult {
  passed: boolean;
  checks: VerificationCheck[];
  receipt: Record<string, unknown>;
  page_count: number;
}
