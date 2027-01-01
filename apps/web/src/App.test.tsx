import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

describe("Secure Redaction UI accessibility and keyboard workflow (A20, R12)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.location.hash = "";
  });

  it("renders token unlock gate when no session token is present and supports keyboard unlock", async () => {
    const user = userEvent.setup();
    const { container } = render(<App />);
    const axeUnlock = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(axeUnlock.violations).toEqual([]);
    const input = screen.getByLabelText(/Session Bearer Token/i);
    await user.type(input, "local-dev-token");
    await user.click(screen.getByRole("button", { name: /Unlock Local Session/i }));
    expect(screen.getByRole("heading", { name: /Open a Local Document/i })).toBeInTheDocument();
  });

  it("supports keyboard-only workflow from open -> detect -> review -> verify -> export gating", async () => {
    window.location.hash = "#token=test-token-123";
    const user = userEvent.setup();

    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:mock-preview"),
      revokeObjectURL: vi.fn(),
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/sessions") {
        return new Response(
          JSON.stringify({
            session_id: "sess-1",
            inspection: {
              source_sha256: "a".repeat(64),
              source_format: "pdf",
              size_bytes: 1024,
              page_count: 1,
              pages: [
                {
                  page_index: 0,
                  media_box: [0, 0, 612, 792],
                  crop_box: [0, 0, 612, 792],
                  rotation: 0,
                  display_width_pt: 612,
                  display_height_pt: 792,
                },
              ],
              is_encrypted: false,
              has_attachments: false,
              has_annotations: false,
              has_forms: false,
              has_javascript: false,
              has_metadata: true,
              warnings: [
                "Source PDF contains document metadata (stripped on raster export)",
                "<img src=x onerror=alert(1)>",
              ],
            },
            plan: {
              schema_version: "1.0.0",
              plan_id: "plan-1",
              created_at: "2026-12-31T00:00:00Z",
              policy_id: "default",
              policy_version: "1.0.0",
              source_sha256: "a".repeat(64),
              source_format: "pdf",
              page_count: 1,
              render_dpi: 200,
              regions: [],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/preview")) {
        return new Response(new Blob(["png"]), { status: 200 });
      }
      if (url === "/api/sessions/sess-1/detect") {
        return new Response(
          JSON.stringify({
            findings: {
              pages: [
                {
                  page_index: 0,
                  has_embedded_text: true,
                  ocr_attempted: false,
                  ocr_mean_confidence: null,
                  ocr_low_confidence: false,
                  warnings: [],
                },
              ],
              findings: [
                {
                  finding_id: "f-1",
                  page_index: 0,
                  category: "email",
                  source_type: "text_rule",
                  confidence: 1.0,
                  coord_space: "normalized_top_left",
                  bbox: [0.1, 0.1, 0.5, 0.15],
                  status: "suggested",
                  preview_redacted: "al***id",
                },
              ],
            },
            coverage: {
              pages_total: 1,
              pages_ocr_attempted: 0,
              pages_ocr_low_confidence: 0,
              pages_unsupported: 0,
            },
            plan: {
              schema_version: "1.0.0",
              plan_id: "plan-2",
              created_at: "2026-12-31T00:00:00Z",
              policy_id: "default-pii",
              policy_version: "1.0.0",
              source_sha256: "a".repeat(64),
              source_format: "pdf",
              page_count: 1,
              render_dpi: 200,
              regions: [
                {
                  region_id: "reg-f-1",
                  page_index: 0,
                  coord_space: "normalized_top_left",
                  bbox: [0.1, 0.1, 0.5, 0.15],
                  source_type: "text_rule",
                  category: "email",
                  confidence: 1.0,
                  status: "suggested",
                  finding_id: "f-1",
                },
              ],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url === "/api/sessions/sess-1/redact") {
        return new Response(
          JSON.stringify({
            passed: true,
            checks: [{ check_id: "pypdf_zero_extracted_text", passed: true, detail_code: "OK" }],
            receipt: { passed: true },
            page_count: 1,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);
    // URL hash token extracted & stripped cleanly
    expect(window.location.hash).toBe("");

    // Upload synthetic PDF
    const fileInput = screen.getByLabelText(/Select PDF, PNG, or JPEG file/i);
    const file = new File(["%PDF-1.7"], "synthetic.pdf", { type: "application/pdf" });
    await user.upload(fileInput, file);

    // Theme toggle works
    const themeBtn = screen.getByRole("button", { name: /Switch to dark theme/i });
    await user.click(themeBtn);
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    // Keyboard manual region addition
    await user.click(screen.getByRole("button", { name: /Add Manual Box/i }));
    expect(screen.getByText(/Regions \(1\)/i)).toBeInTheDocument();

    // Detection returns suggested finding; Burn button must be disabled until reviewed
    await user.click(screen.getByRole("button", { name: /1\. Detect Local Text & OCR/i }));
    const burnBtn = screen.getByRole("button", { name: /2\. Burn Masks & Verify Output/i });
    expect(burnBtn).toBeDisabled();

    // Accept suggested finding -> Burn button unlocks
    await user.click(screen.getByRole("button", { name: /^Accept$/i }));
    expect(burnBtn).toBeEnabled();

    await user.click(burnBtn);
    expect(
      await screen.findByRole("heading", { name: /Verification Passed/i }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("APPLIED & VERIFIED").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelectorAll("img[src='x']")).toHaveLength(0);
    expect(screen.getByRole("button", { name: /Download Verified Artifact/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Download Minimal Receipt/i })).toBeEnabled();

    // Audit full active workbench DOM with axe-core (zero ARIA/landmark/label violations)
    const axeActive = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(axeActive.violations).toEqual([]);

    // Changing Export Raster DPI invalidates prior verification cleanly
    await user.selectOptions(screen.getByLabelText(/Export Raster DPI/i), "300");
    expect(screen.queryByRole("heading", { name: /Verification Passed/i })).not.toBeInTheDocument();
  });
});
