import { version } from "../package.json";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiClient } from "./api";
import type {
  DetectionCoverage,
  DetectionFinding,
  DetectionPageInfo,
  DocumentInspection,
  PlanRegion,
  RedactResult,
} from "./types";

const WORKFLOW_STEPS = [
  "open",
  "inspect",
  "detect",
  "review",
  "redact",
  "verify",
  "export",
] as const;

type WorkflowStep = (typeof WORKFLOW_STEPS)[number];

function extractInitialToken(): string {
  const hash = window.location.hash || "";
  const match = hash.match(/token=([^&]+)/);
  if (match && match[1]) {
    const tok = decodeURIComponent(match[1]);
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    return tok;
  }
  return "";
}

export function App() {
  const [token, setToken] = useState<string>(extractInitialToken);
  const [tokenDraft, setTokenDraft] = useState<string>("");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [step, setStep] = useState<WorkflowStep>("open");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState<string>("");

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [inspection, setInspection] = useState<DocumentInspection | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(0);
  const [zoom, setZoom] = useState<number>(1.0);
  const [viewMode, setViewMode] = useState<"source" | "output">("source");
  const [renderDpi, setRenderDpi] = useState<number>(200);

  const [regions, setRegions] = useState<PlanRegion[]>([]);
  const [undoStack, setUndoStack] = useState<PlanRegion[][]>([]);
  const [findingsMap, setFindingsMap] = useState<Record<string, DetectionFinding>>({});
  const [pageDetectInfo, setPageDetectInfo] = useState<DetectionPageInfo[]>([]);
  const [coverage, setCoverage] = useState<DetectionCoverage | null>(null);
  const [redactResult, setRedactResult] = useState<RedactResult | null>(null);
  const [showExportConfirm, setShowExportConfirm] = useState<boolean>(false);
  const [showHelp, setShowHelp] = useState<boolean>(false);

  const [sourceImageUrl, setSourceImageUrl] = useState<string | null>(null);
  const [outputImageUrl, setOutputImageUrl] = useState<string | null>(null);

  // Manual keyboard box entry state (accessible alternative to drag-drawing)
  const [manualCoords, setManualCoords] = useState({ x0: "0.10", y0: "0.10", x1: "0.45", y1: "0.20" });

  // Pointer drag state on stage
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const [dragCurrent, setDragCurrent] = useState<{ x: number; y: number } | null>(null);

  const client = useMemo(() => (token ? new ApiClient(token) : null), [token]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const unreviewedCount = useMemo(
    () => regions.filter((r) => r.status === "suggested").length,
    [regions],
  );
  const acceptedCount = useMemo(
    () => regions.filter((r) => r.status === "accepted").length,
    [regions],
  );

  const pushRegions = useCallback((next: PlanRegion[]) => {
    setRegions((prev) => {
      setUndoStack((st) => [...st.slice(-24), prev]);
      return next;
    });
    // Invalidate previous verification whenever masks change
    setRedactResult(null);
    setViewMode("source");
    setShowExportConfirm(false);
  }, []);

  const handleUndo = useCallback(() => {
    setUndoStack((st) => {
      if (st.length === 0) return st;
      const previous = st[st.length - 1];
      setRegions(previous);
      setRedactResult(null);
      setViewMode("source");
      setAnnouncement("Undid last region change.");
      return st.slice(0, -1);
    });
  }, []);

  // Load preview image when session / currentPage / viewMode changes
  useEffect(() => {
    if (!client || !sessionId) return;
    let active = true;
    let createdUrl: string | null = null;
    client
      .fetchPageImageBlobUrl(sessionId, currentPage, "source")
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setSourceImageUrl(url);
      })
      .catch((e) => {
        if (active) setError(String(e.message || e));
      });
    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [client, sessionId, currentPage]);

  useEffect(() => {
    if (!client || !sessionId || !redactResult?.passed) {
      setOutputImageUrl(null);
      return;
    }
    let active = true;
    let createdUrl: string | null = null;
    client
      .fetchPageImageBlobUrl(sessionId, currentPage, "output")
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setOutputImageUrl(url);
      })
      .catch(() => {
        if (active) setOutputImageUrl(null);
      });
    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [client, sessionId, currentPage, redactResult]);

  // Global keyboard shortcuts (A20)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT";
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        handleUndo();
        return;
      }
      if (isInput) return;
      if (e.key === "ArrowRight" || e.key === "n") {
        if (inspection && currentPage < inspection.page_count - 1) {
          setCurrentPage((p) => p + 1);
        }
      } else if (e.key === "ArrowLeft" || e.key === "p") {
        if (currentPage > 0) {
          setCurrentPage((p) => p - 1);
        }
      } else if (e.key === "+" || e.key === "=") {
        setZoom((z) => Math.min(2.5, Number((z + 0.15).toFixed(2))));
      } else if (e.key === "-") {
        setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))));
      } else if (e.key === "?") {
        setShowHelp((h) => !h);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentPage, inspection, handleUndo]);

  async function handleOpenFile(file: File | undefined) {
    if (!file || !client) return;
    setError(null);
    setBusy("Inspecting document in isolated worker...");
    try {
      if (sessionId) {
        await client.closeSession(sessionId).catch(() => undefined);
      }
      const res = await client.openDocument(file);
      setSessionId(res.session_id);
      setInspection(res.inspection);
      setRegions(res.plan.regions);
      setUndoStack([]);
      setFindingsMap({});
      setPageDetectInfo([]);
      setCoverage(null);
      setRedactResult(null);
      setViewMode("source");
      setCurrentPage(0);
      setStep("inspect");
      setAnnouncement(
        `Opened ${res.inspection.source_format.toUpperCase()} with ${res.inspection.page_count} page(s).`,
      );
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to open document");
    } finally {
      setBusy(null);
    }
  }

  async function handleDetect() {
    if (!client || !sessionId) return;
    setError(null);
    setBusy("Running local text extraction and offline OCR...");
    try {
      const res = await client.runDetection(sessionId);
      const map: Record<string, DetectionFinding> = {};
      for (const f of res.findings.findings) {
        map[f.finding_id] = f;
      }
      setFindingsMap(map);
      setPageDetectInfo(res.findings.pages);
      setCoverage(res.coverage);
      // Preserve existing manual regions while replacing auto suggestions
      const manualOnly = regions.filter((r) => r.source_type === "manual");
      pushRegions([...manualOnly, ...res.plan.regions]);
      setStep("review");
      setAnnouncement(
        `Detection complete: ${res.findings.findings.length} suggested finding(s) require review.`,
      );
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Detection failed");
    } finally {
      setBusy(null);
    }
  }

  async function handleRedactAndVerify() {
    if (!client || !sessionId) return;
    if (unreviewedCount > 0) {
      setError("All suggested findings must be accepted or rejected before redaction.");
      return;
    }
    setError(null);
    setStep("redact");
    setBusy("Reconstructing sanitized pixels and verifying independently...");
    try {
      const res = await client.executeRedact(sessionId, regions, renderDpi);
      setRedactResult(res);
      setStep(res.passed ? "verify" : "review");
      if (res.passed) {
        setViewMode("output");
        setShowExportConfirm(true);
        setAnnouncement("Independent verification passed. Artifact ready for export.");
      } else {
        setAnnouncement("Verification failed. Export remains blocked.");
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Redaction or verification failed");
      setRedactResult(null);
    } finally {
      setBusy(null);
    }
  }

  async function handleDownload(kind: "export" | "receipt") {
    if (!client || !sessionId || !redactResult?.passed) return;
    setError(null);
    try {
      const blob = await client.downloadArtifact(sessionId, kind);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const ext = inspection?.source_format === "pdf" ? "pdf" : inspection?.source_format || "pdf";
      a.download = kind === "export" ? `redacted_verified.${ext}` : "redaction_receipt.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setStep("export");
      setAnnouncement(kind === "export" ? "Downloaded verified output." : "Downloaded receipt.");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Download failed");
    }
  }

  async function handleCloseSession() {
    if (client && sessionId) {
      await client.closeSession(sessionId).catch(() => undefined);
    }
    setSessionId(null);
    setInspection(null);
    setRegions([]);
    setUndoStack([]);
    setFindingsMap({});
    setPageDetectInfo([]);
    setCoverage(null);
    setRedactResult(null);
    setShowExportConfirm(false);
    setStep("open");
    setAnnouncement("Closed session and purged temporary workspace.");
  }

  function addManualNormalizedBox(nx0: number, ny0: number, nx1: number, ny1: number) {
    const sx0 = Math.max(0, Math.min(nx0, nx1));
    const sy0 = Math.max(0, Math.min(ny0, ny1));
    const sx1 = Math.min(1, Math.max(nx0, nx1));
    const sy1 = Math.min(1, Math.max(ny0, ny1));
    if (sx1 - sx0 < 0.005 || sy1 - sy0 < 0.005) return;
    const newReg: PlanRegion = {
      region_id: `man-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
      page_index: currentPage,
      coord_space: "normalized_top_left",
      bbox: [
        Number(sx0.toFixed(4)),
        Number(sy0.toFixed(4)),
        Number(sx1.toFixed(4)),
        Number(sy1.toFixed(4)),
      ],
      source_type: "manual",
      category: "manual",
      confidence: 1.0,
      status: "accepted",
    };
    pushRegions([...regions, newReg]);
    setAnnouncement(`Added manual redaction box on page ${currentPage + 1}.`);
  }

  function updateRegionStatus(regionId: string, status: "accepted" | "rejected") {
    pushRegions(regions.map((r) => (r.region_id === regionId ? { ...r, status } : r)));
  }

  function deleteRegion(regionId: string) {
    pushRegions(regions.filter((r) => r.region_id !== regionId));
  }

  function bulkReview(status: "accepted" | "rejected") {
    pushRegions(
      regions.map((r) => (r.status === "suggested" ? { ...r, status } : r)),
    );
  }

  function getStageRelativePoint(e: React.PointerEvent<HTMLDivElement>) {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    };
  }

  const pageRegions = regions.filter((r) => r.page_index === currentPage);
  const currentDetectInfo = pageDetectInfo.find((p) => p.page_index === currentPage);

  if (!token) {
    return (
      <main style={{ maxWidth: 520, margin: "4rem auto", padding: "1.5rem" }}>
        <h1>Secure Redaction Workbench</h1>
        <p>
          Local offline mode. Paste the per-session token printed by{" "}
          <code>secure-redaction serve</code> to unlock this loopback session.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (tokenDraft.trim()) setToken(tokenDraft.trim());
          }}
        >
          <label htmlFor="session-token-input" style={{ display: "block", marginBottom: "0.5rem" }}>
            Session Bearer Token
          </label>
          <input
            id="session-token-input"
            type="password"
            value={tokenDraft}
            onChange={(e) => setTokenDraft(e.target.value)}
            required
            style={{ width: "100%", padding: "0.5rem", marginBottom: "0.75rem" }}
          />
          <button type="submit" className="btn btn-primary">
            Unlock Local Session
          </button>
        </form>
      </main>
    );
  }

  return (
    <div>
      <a href="#main-workbench" className="skip-link">
        Skip to document workspace
      </a>
      <div className="sr-only" aria-live="polite">
        {announcement}
      </div>

      <header className="topbar">
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <strong>Secure Redaction <small>v{version}</small></strong>
          <nav aria-label="Workflow steps">
            <ol className="stepper">
              {WORKFLOW_STEPS.map((s) => (
                <li
                  key={s}
                  className="step-pill"
                  aria-current={step === s ? "step" : undefined}
                >
                  {s}
                </li>
              ))}
            </ol>
          </nav>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          <button
            type="button"
            className="btn"
            onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
          >
            Theme: {theme === "light" ? "Light" : "Dark"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setShowHelp((h) => !h)}
            aria-expanded={showHelp}
          >
            Shortcuts (?)
          </button>
          {sessionId && (
            <button type="button" className="btn btn-danger" onClick={handleCloseSession}>
              Close & Purge Temp
            </button>
          )}
        </div>
      </header>

      {showHelp && (
        <section
          aria-label="Keyboard shortcuts"
          className="banner"
          style={{ margin: "0.5rem 1rem", background: "var(--surface)" }}
        >
          <strong>Keyboard Shortcuts:</strong> Left/Right or p/n = Prev/Next page; + / - = Zoom;
          Ctrl+Z = Undo; ? = Toggle this help. You can also add boxes by coordinates below.
        </section>
      )}

      {error && (
        <div role="alert" className="banner banner-danger" style={{ margin: "0.5rem 1rem" }}>
          <strong>Error:</strong> {error}
        </div>
      )}

      {busy && (
        <div role="status" className="banner" style={{ margin: "0.5rem 1rem" }}>
          {busy}
        </div>
      )}

      {!inspection ? (
        <main id="main-workbench" style={{ maxWidth: 680, margin: "3rem auto", padding: "1.5rem" }}>
          <section
            style={{
              border: "2px dashed var(--border)",
              borderRadius: 8,
              padding: "2rem",
              background: "var(--surface)",
            }}
          >
            <h1>Open a Local Document</h1>
            <p>
              Files are processed strictly on this machine with no outbound network calls. Originals
              are never modified. High-assurance export reconstructs pages from masked pixels.
            </p>
            <label htmlFor="file-upload" style={{ display: "block", fontWeight: 600, marginBottom: "0.5rem" }}>
              Select PDF, PNG, or JPEG file
            </label>
            <input
              id="file-upload"
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
              onChange={(e) => handleOpenFile(e.target.files?.[0])}
            />
          </section>
        </main>
      ) : (
        <div className="workspace">
          <nav className="rail" aria-label="Document pages">
            <h2 style={{ fontSize: "0.95rem", marginTop: 0 }}>
              Pages ({inspection.page_count})
            </h2>
            <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "0.4rem" }}>
              {inspection.pages.map((p) => {
                const count = regions.filter(
                  (r) => r.page_index === p.page_index && r.status !== "rejected",
                ).length;
                const dInfo = pageDetectInfo.find((d) => d.page_index === p.page_index);
                return (
                  <li key={p.page_index}>
                    <button
                      type="button"
                      className={`btn ${currentPage === p.page_index ? "btn-primary" : ""}`}
                      style={{ width: "100%", textAlign: "left" }}
                      aria-current={currentPage === p.page_index ? "page" : undefined}
                      onClick={() => setCurrentPage(p.page_index)}
                    >
                      Page {p.page_index + 1}
                      {p.rotation !== 0 ? ` (${p.rotation}°)` : ""}
                      {count > 0 ? ` • ${count} box` : ""}
                      {dInfo?.ocr_low_confidence ? " • LOW OCR" : ""}
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>

          <main id="main-workbench" className="canvas-area">
            <div className="toolbar" role="toolbar" aria-label="Document viewer controls">
              <button
                type="button"
                className="btn"
                disabled={currentPage <= 0}
                onClick={() => setCurrentPage((p) => Math.max(0, p - 1))}
              >
                Prev Page
              </button>
              <button
                type="button"
                className="btn"
                disabled={currentPage >= inspection.page_count - 1}
                onClick={() => setCurrentPage((p) => Math.min(inspection.page_count - 1, p + 1))}
              >
                Next Page
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))}
                aria-label="Zoom out"
              >
                Zoom -
              </button>
              <span aria-label="Current zoom">{Math.round(zoom * 100)}%</span>
              <button
                type="button"
                className="btn"
                onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.15).toFixed(2))))}
                aria-label="Zoom in"
              >
                Zoom +
              </button>
              <button
                type="button"
                className="btn"
                disabled={undoStack.length === 0}
                onClick={handleUndo}
              >
                Undo ({undoStack.length})
              </button>

              <button
                type="button"
                className={`btn ${viewMode === "source" ? "btn-primary" : ""}`}
                onClick={() => setViewMode("source")}
              >
                Source Preview
              </button>
              <button
                type="button"
                className={`btn ${viewMode === "output" ? "btn-primary" : ""}`}
                disabled={!redactResult?.passed}
                onClick={() => setViewMode("output")}
              >
                Verified Output Preview
              </button>
            </div>

            {viewMode === "source" ? (
              <div className="banner banner-warn" style={{ marginBottom: "0.75rem" }}>
                <strong>Draft Preview (Unverified):</strong> Draw rectangles on the page or use
                keyboard region coordinates below. Nothing is exported until independent
                verification passes.
              </div>
            ) : (
              <div className="banner banner-ok" style={{ marginBottom: "0.75rem" }}>
                <strong>Verified Output Preview:</strong> Masks burned into fresh raster pixels and
                independently verified.
              </div>
            )}

            <div
              ref={stageRef}
              className="page-stage"
              style={{ width: `${Math.round(620 * zoom)}px` }}
              onPointerDown={(e) => {
                if (viewMode !== "source") return;
                const pt = getStageRelativePoint(e);
                if (pt) {
                  e.currentTarget.setPointerCapture?.(e.pointerId);
                  setDragStart(pt);
                  setDragCurrent(pt);
                }
              }}
              onPointerMove={(e) => {
                if (!dragStart) return;
                const pt = getStageRelativePoint(e);
                if (pt) setDragCurrent(pt);
              }}
              onPointerCancel={() => {
                setDragStart(null);
                setDragCurrent(null);
              }}
              onPointerUp={() => {
                if (dragStart && dragCurrent) {
                  addManualNormalizedBox(dragStart.x, dragStart.y, dragCurrent.x, dragCurrent.y);
                }
                setDragStart(null);
                setDragCurrent(null);
              }}
            >
              {(viewMode === "output" ? outputImageUrl : sourceImageUrl) ? (
                <img
                  src={(viewMode === "output" ? outputImageUrl : sourceImageUrl) || ""}
                  alt={`Document page ${currentPage + 1} (${viewMode})`}
                  style={{ width: "100%", height: "auto", display: "block" }}
                  draggable={false}
                />
              ) : (
                <div style={{ padding: "4rem", textAlign: "center" }}>Loading page preview...</div>
              )}

              {viewMode === "source" &&
                pageRegions.map((reg) => {
                  const [x0, y0, x1, y1] = reg.bbox;
                  const cls =
                    reg.status === "accepted"
                      ? "overlay-accepted"
                      : reg.status === "suggested"
                        ? "overlay-suggested"
                        : "overlay-rejected";
                  return (
                    <div
                      key={reg.region_id}
                      className={`overlay-box ${cls}`}
                      style={{
                        left: `${x0 * 100}%`,
                        top: `${y0 * 100}%`,
                        width: `${(x1 - x0) * 100}%`,
                        height: `${(y1 - y0) * 100}%`,
                      }}
                      title={`${reg.category} (${reg.status})`}
                    />
                  );
                })}

              {viewMode === "source" && dragStart && dragCurrent && (
                <div
                  className="overlay-box overlay-draft"
                  style={{
                    left: `${Math.min(dragStart.x, dragCurrent.x) * 100}%`,
                    top: `${Math.min(dragStart.y, dragCurrent.y) * 100}%`,
                    width: `${Math.abs(dragCurrent.x - dragStart.x) * 100}%`,
                    height: `${Math.abs(dragCurrent.y - dragStart.y) * 100}%`,
                  }}
                />
              )}
            </div>

            <form
              aria-label="Add manual redaction region by normalized coordinates"
              style={{
                marginTop: "0.75rem",
                display: "flex",
                flexWrap: "wrap",
                gap: "0.4rem",
                alignItems: "center",
                background: "var(--surface)",
                padding: "0.5rem",
                borderRadius: 6,
                border: "1px solid var(--border)",
              }}
              onSubmit={(e) => {
                e.preventDefault();
                addManualNormalizedBox(
                  Number(manualCoords.x0),
                  Number(manualCoords.y0),
                  Number(manualCoords.x1),
                  Number(manualCoords.y1),
                );
              }}
            >
              <strong style={{ fontSize: "0.85rem" }}>Keyboard Box (0–1):</strong>
              {(["x0", "y0", "x1", "y1"] as const).map((k) => (
                <label key={k} style={{ fontSize: "0.8rem" }}>
                  {k}{" "}
                  <input
                    aria-label={`Box ${k}`}
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    value={manualCoords[k]}
                    onChange={(e) =>
                      setManualCoords((prev) => ({ ...prev, [k]: e.target.value }))
                    }
                    style={{ width: 64 }}
                  />
                </label>
              ))}
              <button type="submit" className="btn">
                Add Manual Box
              </button>
            </form>
          </main>

          <aside className="rail-right" aria-label="Detection, review, and verification panel">
            <section>
              <h2 style={{ fontSize: "1rem", margin: "0 0 0.5rem 0" }}>Actions</h2>
              <div style={{ display: "grid", gap: "0.5rem" }}>
                <button type="button" className="btn" onClick={handleDetect} disabled={!!busy}>
                  1. Detect Local Text & OCR
                </button>
                <label style={{ fontSize: "0.85rem" }}>
                  Export Raster DPI:{" "}
                  <select
                    aria-label="Export Raster DPI"
                    value={renderDpi}
                    onChange={(e) => {
                      setRenderDpi(Number(e.target.value));
                      setRedactResult(null);
                      setShowExportConfirm(false);
                      setViewMode("source");
                    }}
                  >
                    <option value={150}>150 DPI (Faster)</option>
                    <option value={200}>200 DPI (Standard)</option>
                    <option value={300}>300 DPI (High Detail)</option>
                  </select>
                </label>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleRedactAndVerify}
                  disabled={!!busy || unreviewedCount > 0}
                >
                  2. Burn Masks & Verify Output
                </button>
              </div>
              {unreviewedCount > 0 && (
                <p style={{ fontSize: "0.85rem", color: "var(--warn-text)" }}>
                  Review required: {unreviewedCount} suggested finding(s) pending Accept/Reject.
                </p>
              )}
            </section>

            {(inspection.warnings.length > 0 ||
              (currentDetectInfo && currentDetectInfo.warnings.length > 0) ||
              coverage) && (
              <section aria-label="Coverage and security warnings" className="banner banner-warn">
                <strong>Coverage & Warnings</strong>
                {coverage && (
                  <p style={{ margin: "0.25rem 0" }}>
                    OCR attempted on {coverage.pages_ocr_attempted}/{coverage.pages_total} page(s);
                    low-confidence: {coverage.pages_ocr_low_confidence}; unsupported:{" "}
                    {coverage.pages_unsupported}.
                  </p>
                )}
                <ul style={{ margin: "0.25rem 0", paddingLeft: "1.1rem" }}>
                  {inspection.warnings.map((w, i) => (
                    <li key={`iw-${i}`}>{w}</li>
                  ))}
                  {currentDetectInfo?.warnings.map((w, i) => (
                    <li key={`dw-${i}`}>{w}</li>
                  ))}
                </ul>
              </section>
            )}

            <section aria-label="Regions and findings">
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: "0.4rem",
                }}
              >
                <h2 style={{ fontSize: "1rem", margin: 0 }}>
                  Regions ({regions.length})
                </h2>
                {unreviewedCount > 0 && (
                  <div style={{ display: "flex", gap: "0.25rem" }}>
                    <button type="button" className="btn" onClick={() => bulkReview("accepted")}>
                      Accept All
                    </button>
                    <button type="button" className="btn" onClick={() => bulkReview("rejected")}>
                      Reject All
                    </button>
                  </div>
                )}
              </div>

              <div style={{ display: "grid", gap: "0.5rem" }}>
                {regions.length === 0 && (
                  <p style={{ fontSize: "0.85rem", color: "var(--text-muted)" }}>
                    No regions yet. Draw on the page or run local detection.
                  </p>
                )}
                {regions.map((r) => {
                  const finding = r.finding_id ? findingsMap[r.finding_id] : undefined;
                  const statusLabel =
                    r.status === "accepted" && redactResult?.passed
                      ? "APPLIED & VERIFIED"
                      : r.status.toUpperCase();
                  return (
                    <div key={r.region_id} className="finding-card">
                      <div style={{ display: "flex", justifyContent: "space-between", gap: "0.4rem" }}>
                        <span className="badge">{statusLabel}</span>
                        <span style={{ fontSize: "0.8rem" }}>
                          Page {r.page_index + 1} • {r.category}
                        </span>
                      </div>
                      <div style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
                        Source: {r.source_type} • Conf: {Math.round(r.confidence * 100)}%
                        {finding ? ` • Preview: ${finding.preview_redacted}` : ""}
                      </div>
                      <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                        {r.status !== "accepted" && (
                          <button
                            type="button"
                            className="btn"
                            onClick={() => updateRegionStatus(r.region_id, "accepted")}
                          >
                            Accept
                          </button>
                        )}
                        {r.status !== "rejected" && (
                          <button
                            type="button"
                            className="btn"
                            onClick={() => updateRegionStatus(r.region_id, "rejected")}
                          >
                            Reject
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-danger"
                          onClick={() => deleteRegion(r.region_id)}
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {redactResult && (
              <section
                aria-label="Verification and export confirmation"
                className={`banner ${redactResult.passed ? "banner-ok" : "banner-danger"}`}
              >
                <h2 style={{ fontSize: "1rem", margin: "0 0 0.35rem 0" }}>
                  {redactResult.passed ? "Verification Passed" : "Verification Failed"}
                </h2>
                <p style={{ margin: "0.25rem 0", fontSize: "0.85rem" }}>
                  Accepted regions applied: {acceptedCount}. High-assurance raster mode removes
                  selectable text and accessibility tags from output PDF.
                </p>
                <ul style={{ margin: "0.25rem 0", paddingLeft: "1.1rem", fontSize: "0.82rem" }}>
                  {redactResult.checks.map((c) => (
                    <li key={c.check_id}>
                      {c.passed ? "PASS" : "FAIL"} — {c.check_id} ({c.detail_code})
                    </li>
                  ))}
                </ul>
                {showExportConfirm && (
                  <div style={{ display: "grid", gap: "0.4rem", marginTop: "0.5rem" }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={!redactResult.passed}
                      onClick={() => handleDownload("export")}
                    >
                      Download Verified Artifact
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={!redactResult.passed}
                      onClick={() => handleDownload("receipt")}
                    >
                      Download Minimal Receipt
                    </button>
                  </div>
                )}
              </section>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

export default App;
