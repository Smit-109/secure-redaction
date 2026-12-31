import type {
  DetectionCoverage,
  DetectionFinding,
  DetectionPageInfo,
  DocumentInspection,
  PlanRegion,
  RedactResult,
  RedactionPlan,
} from "./types";

export class ApiClient {
  private token: string;

  constructor(token: string) {
    this.token = token;
  }

  private authHeaders(extra?: Record<string, string>): HeadersInit {
    return {
      Authorization: `Bearer ${this.token}`,
      ...(extra ?? {}),
    };
  }

  async openDocument(file: File): Promise<{
    session_id: string;
    inspection: DocumentInspection;
    plan: RedactionPlan;
  }> {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/sessions", {
      method: "POST",
      headers: this.authHeaders(),
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err?.detail?.message || err?.message || `Open failed (${res.status})`);
    }
    return res.json();
  }

  async fetchPageImageBlobUrl(
    sessionId: string,
    pageIndex: number,
    kind: "source" | "output",
  ): Promise<string> {
    const path =
      kind === "source"
        ? `/api/sessions/${sessionId}/pages/${pageIndex}/preview`
        : `/api/sessions/${sessionId}/output/pages/${pageIndex}/preview`;
    const res = await fetch(path, { headers: this.authHeaders() });
    if (!res.ok) {
      throw new Error(`Preview unavailable (${res.status})`);
    }
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  }

  async runDetection(sessionId: string): Promise<{
    findings: {
      pages: DetectionPageInfo[];
      findings: DetectionFinding[];
    };
    coverage: DetectionCoverage;
    plan: RedactionPlan;
  }> {
    const res = await fetch(`/api/sessions/${sessionId}/detect`, {
      method: "POST",
      headers: this.authHeaders(),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err?.detail?.message || `Detection failed (${res.status})`);
    }
    return res.json();
  }

  async executeRedact(
    sessionId: string,
    regions: PlanRegion[],
    renderDpi: number,
  ): Promise<RedactResult> {
    const res = await fetch(`/api/sessions/${sessionId}/redact`, {
      method: "POST",
      headers: this.authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ regions, render_dpi: renderDpi, pad_px: 1 }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err?.detail?.message || `Verification/redaction failed (${res.status})`);
    }
    return res.json();
  }

  async downloadArtifact(sessionId: string, kind: "export" | "receipt"): Promise<Blob> {
    const res = await fetch(`/api/sessions/${sessionId}/${kind}`, {
      headers: this.authHeaders(),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err?.detail?.message || `Download failed (${res.status})`);
    }
    return res.blob();
  }

  async closeSession(sessionId: string): Promise<void> {
    await fetch(`/api/sessions/${sessionId}`, {
      method: "DELETE",
      headers: this.authHeaders(),
    });
  }
}
