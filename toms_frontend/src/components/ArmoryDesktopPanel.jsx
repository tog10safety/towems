import { useState } from "react";
import { API_BASE, api, getCsrfToken } from "../api/client.js";
import { useApi } from "../hooks/useApi.js";
import { formatDateTime } from "../utils/format.js";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Loading,
  Modal,
  Table,
  Textarea,
} from "./ui.jsx";

const STATUS_TONES = {
  available: "success",
  downloaded: "muted",
  request_pending: "warning",
  approved: "success",
  denied: "danger",
};

function unitLabel(unit) {
  if (!unit) return "the unit";
  return unit.acronym ? `${unit.acronym} — ${unit.name}` : unit.name;
}

function fileSize(bytes) {
  const value = Number(bytes) || 0;
  if (!value) return "—";
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

const INSTALLER_FRAME_NAME = "towems-installer-download";

/**
 * Let the browser own the installer response.
 *
 * A POST form keeps Django's CSRF check and the endpoint's one-time lock, but
 * unlike a fetch + blob it goes through the browser's native download stream:
 * the 95 MB build is written as it arrives instead of being buffered in memory,
 * and the downloads UI can show progress.
 */
function startInstallerDownload(token) {
  let frame = document.querySelector(`iframe[name="${INSTALLER_FRAME_NAME}"]`);
  if (!frame) {
    frame = document.createElement("iframe");
    frame.name = INSTALLER_FRAME_NAME;
    frame.title = "Installer download";
    frame.hidden = true;
    frame.style.display = "none";
    document.body.appendChild(frame);
  }

  const form = document.createElement("form");
  form.method = "POST";
  // DRF's session-auth CSRF check reads the form token from a parsed multipart
  // body; use the browser's multipart form encoding rather than URL encoding.
  form.enctype = "multipart/form-data";
  form.action = `${API_BASE}/armory/desktop-installer/download/`;
  form.target = INSTALLER_FRAME_NAME;
  form.hidden = true;
  form.style.display = "none";

  const csrf = document.createElement("input");
  csrf.type = "hidden";
  csrf.name = "csrfmiddlewaretoken";
  csrf.value = token;
  form.appendChild(csrf);

  document.body.appendChild(form);
  form.submit();
  form.remove();
}

export default function ArmoryDesktopPanel({
  isLogisticsOfficer,
  isAdministrator,
  currentUserId,
}) {
  const state = useApi("/armory/desktop-installer/");
  const [notice, setNotice] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState("");
  const [enrollmentToken, setEnrollmentToken] = useState(null);
  const [requestOpen, setRequestOpen] = useState(false);
  const [requestReason, setRequestReason] = useState("");
  const [decision, setDecision] = useState(null);
  const [decisionNote, setDecisionNote] = useState("");

  if (state.loading && !state.data) {
    return <Loading label="Loading desktop installer status…" />;
  }
  if (state.error) {
    return <ErrorBanner message={state.error} onRetry={state.reload} />;
  }
  if (!state.data) {
    return <EmptyState message="No desktop installer information is available." />;
  }

  const data = state.data;
  const viewer = data.viewer ?? {};
  const installer = data.installer ?? {};
  const installation = data.installation;
  const downloads = data.downloads ?? [];
  const pendingRequests = data.pending_requests ?? [];
  const installations = data.installations ?? [];
  const unit = viewer.unit;

  async function generateEnrollmentToken({ quiet = false } = {}) {
    setBusy("token");
    setActionError("");
    try {
      const result = await api.post(
        "/armory/desktop-installer/enrollment-token/",
        {}
      );
      setEnrollmentToken(result);
      if (!quiet) {
        setNotice(
          "Activation token ready. Copy it now and enter it in TOWEMS Armory on the unit workstation."
        );
      }
      state.reload();
      return result;
    } catch (err) {
      setActionError(
        err.message || "Unable to generate the desktop activation token."
      );
      return null;
    } finally {
      setBusy("");
    }
  }

  async function copyEnrollmentToken() {
    const value = enrollmentToken?.token;
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setNotice("Activation token copied to the clipboard.");
    } catch {
      window.prompt("Copy the activation token:", value);
    }
  }

  async function downloadInstaller() {
    setBusy("download");
    setActionError("");
    setNotice("");
    setEnrollmentToken(null);
    try {
      await api.ensureCsrf();
      const token = getCsrfToken();
      if (!token) {
        throw new Error(
          "Your session could not be verified. Refresh the page and try again."
        );
      }
      startInstallerDownload(token);
      setNotice(
        `Installer download started for ${unitLabel(
          unit
        )}. The browser will show progress in its downloads list; the link locks once the server registers it.`
      );
      // The browser owns the response now. Wait for the form POST to register
      // the download, then issue the signed one-time activation token.
      window.setTimeout(async () => {
        const result = await generateEnrollmentToken({ quiet: true });
        if (result) {
          setNotice(
            `Installer download started for ${unitLabel(
              unit
            )}. The link is locked and the one-time activation token is ready below.`
          );
        }
      }, 1500);
    } catch (err) {
      setActionError(err.message || "Unable to download the installer.");
      setBusy("");
    }
  }

  async function submitRequest() {
    if (!requestReason.trim()) return;
    setBusy("request");
    setActionError("");
    try {
      await api.post("/armory/desktop-installer/request/", {
        reason: requestReason.trim(),
      });
      setRequestOpen(false);
      setRequestReason("");
      setNotice(
        "Re-download request sent to the Administrator. The download link remains locked until it is approved."
      );
      state.reload();
    } catch (err) {
      setActionError(err.message || "Unable to send the request.");
    } finally {
      setBusy("");
    }
  }

  async function submitDecision() {
    if (!decision) return;
    setBusy("decision");
    setActionError("");
    try {
      await api.post("/armory/desktop-installer/decide/", {
        installation: decision.row.id,
        approve: decision.approve,
        note: decisionNote.trim(),
      });
      setNotice(
        decision.approve
          ? `Re-download approved for ${unitLabel(decision.row.unit)}.`
          : `Re-download declined for ${unitLabel(decision.row.unit)}.`
      );
      setDecision(null);
      setDecisionNote("");
      state.reload();
    } catch (err) {
      setActionError(err.message || "Unable to record the decision.");
    } finally {
      setBusy("");
    }
  }

  const downloadColumns = [
    {
      key: "unit",
      label: "Unit",
      render: (row) => unitLabel(row.unit || unit),
    },
    {
      key: "downloaded_at",
      label: "Downloaded",
      render: (row) => formatDateTime(row.downloaded_at),
    },
    { key: "kind_label", label: "Type" },
    { key: "downloaded_by", label: "By" },
    {
      key: "installer_version",
      label: "Version",
      render: (row) => row.installer_version || "—",
    },
  ];

  return (
    <>
      {notice && <div className="alert alert-success">{notice}</div>}
      <ErrorBanner message={actionError} />

      {isAdministrator && !installer.available && (
        <div className="alert alert-warning">
          The installer build is not present on the server. Publish the current
          TOWEMS-Armory-Setup.exe to the private installer path before anyone
          downloads or re-downloads it.
        </div>
      )}

      {isLogisticsOfficer && (
        <Card title="Unit desktop installation">
          {!unit ? (
            <div className="alert alert-warning">
              Your account has no active Logistics Officer appointment. The
              installer can only be downloaded for the unit where you hold that
              post.
            </div>
          ) : (
            <>
              <div className="btn-row" style={{ justifyContent: "space-between" }}>
                <div>
                  <strong>{unitLabel(unit)}</strong>
                  <p className="hint">
                    The installer is issued to this unit, not to an individual
                    workstation. The first download registers it to the unit.
                  </p>
                </div>
                <div className="btn-row">
                  {installation?.can_download && (
                    <Button
                      type="button"
                      onClick={downloadInstaller}
                      disabled={Boolean(busy) || !installer.available}
                    >
                      {busy === "download"
                        ? "Preparing…"
                        : installation.download_count
                          ? "Download again"
                          : "Download installer"}
                    </Button>
                  )}
                  {installation?.can_request && (
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => {
                        setRequestReason("");
                        setRequestOpen(true);
                      }}
                      disabled={Boolean(busy)}
                    >
                      Request re-download
                    </Button>
                  )}
                </div>
              </div>

              <dl className="details armory-details">
                <div className="detail">
                  <dt>Status</dt>
                  <dd>
                    <Badge tone={STATUS_TONES[installation?.status] ?? "muted"}>
                      {installation?.status_label || "Ready to download"}
                    </Badge>
                  </dd>
                </div>
                <div className="detail">
                  <dt>Registered to</dt>
                  <dd>{unitLabel(installation?.unit || unit)}</dd>
                </div>
                <div className="detail">
                  <dt>Downloads</dt>
                  <dd>{installation?.download_count ?? 0}</dd>
                </div>
                <div className="detail">
                  <dt>First downloaded</dt>
                  <dd>
                    {installation?.downloaded_at
                      ? formatDateTime(installation.downloaded_at)
                      : "—"}
                  </dd>
                </div>
                <div className="detail">
                  <dt>Last downloaded</dt>
                  <dd>
                    {installation?.last_downloaded_at
                      ? `${installation.last_downloaded_by || "—"} · ${formatDateTime(
                          installation.last_downloaded_at
                        )}`
                      : "—"}
                  </dd>
                </div>
                <div className="detail">
                  <dt>Installer</dt>
                  <dd>
                    {installer.available
                      ? `${installer.version || "Current build"} · ${fileSize(
                          installer.size_bytes
                        )}`
                      : "Not published"}
                  </dd>
                </div>
              </dl>

              {installation?.activation?.status === "activated" && (
                <div className="alert alert-success">
                  This unit's desktop app was activated
                  {installation.activation.machine_name
                    ? ` on ${installation.activation.machine_name}`
                    : ""}{" "}
                  on {formatDateTime(installation.activation.activated_at)}.
                  The activation token cannot be used again.
                </div>
              )}

              {!installer.available && (
                <div className="alert alert-danger">
                  The installer build is not present on the server. Ask the
                  Administrator to publish it before downloading.
                </div>
              )}

              {installation?.block_reason &&
                !installation?.can_download &&
                !installation?.can_request && (
                  <div className="alert alert-warning">
                    {installation.block_reason}
                  </div>
                )}

              {installation?.status === "request_pending" && (
                <div className="alert alert-warning">
                  Re-download requested by{" "}
                  {installation.redownload_requested_by || "the Logistics Officer"} on{" "}
                  {formatDateTime(installation.redownload_requested_at)}. Reason:{" "}
                  {installation.redownload_request_reason}
                </div>
              )}

              {installation?.status === "approved" && (
                <div className="alert alert-success">
                  Approved by {installation.redownload_approved_by || "the Administrator"} on{" "}
                  {formatDateTime(installation.redownload_approved_at)}. Download
                  once; the link locks again afterwards.
                  {installation.redownload_approval_note
                    ? ` Note: ${installation.redownload_approval_note}`
                    : ""}
                </div>
              )}

              {installation?.status === "denied" && (
                <div className="alert alert-warning">
                  Declined by {installation.redownload_denied_by || "the Administrator"} on{" "}
                  {formatDateTime(installation.redownload_denied_at)}.
                  {installation.redownload_denial_note
                    ? ` Note: ${installation.redownload_denial_note}`
                    : ""}{" "}
                  You may submit a new request with more detail.
                </div>
              )}

              <p className="hint">
                One installer is issued per unit. After a download, the link is
                disabled and only an Administrator can approve another release.
                This prevents the same unit from repeatedly installing the
                desktop application.
              </p>
            </>
          )}
        </Card>
      )}

      {isLogisticsOfficer &&
        installation?.downloaded_at &&
        installation.activation?.status !== "activated" && (
          <Card title="First activation token">
            {enrollmentToken ? (
              <>
                <p>
                  Enter this token once in TOWEMS Armory on the unit workstation.
                  The desktop app exchanges it for its unit binding, then the token
                  can never be used again.
                </p>
                <code
                  style={{
                    display: "block",
                    padding: "10px 12px",
                    margin: "12px 0",
                    background: "var(--surface-2, #f4f4f0)",
                    border: "1px solid var(--border, #d6d6cc)",
                    borderRadius: 6,
                    wordBreak: "break-all",
                    userSelect: "all",
                  }}
                >
                  {enrollmentToken.token}
                </code>
                <div className="btn-row">
                  <Button type="button" size="sm" onClick={copyEnrollmentToken}>
                    Copy token
                  </Button>
                  <span className="hint">
                    Expires {formatDateTime(enrollmentToken.expires_at)} · one use only
                  </span>
                </div>
              </>
            ) : (
              <>
                <p>
                  A signed token is required the first time TOWEMS Armory opens
                  on the unit workstation. It proves the installer was issued to{" "}
                  {unitLabel(unit)} and can be used once.
                </p>
                <div className="btn-row">
                  <Button
                    type="button"
                    onClick={() => generateEnrollmentToken()}
                    disabled={Boolean(busy)}
                  >
                    {busy === "token"
                      ? "Generating…"
                      : installation.activation?.status === "token_issued"
                        ? "Generate a new token"
                        : "Generate activation token"}
                  </Button>
                  <span className="hint">
                    {installation.activation?.status === "token_issued"
                      ? "The previous token is not shown again; generating a new one replaces it."
                      : "Keep this token out of the installer folder; it is a one-time credential."}
                  </span>
                </div>
              </>
            )}
          </Card>
        )}

      {(isLogisticsOfficer || isAdministrator) && downloads.length > 0 && (
        <Card title="Download record">
          <Table
            rows={downloads}
            empty="No installer downloads recorded."
            columns={downloadColumns}
          />
        </Card>
      )}

      {isAdministrator && (
        <Card title="Re-download requests">
          <Table
            rows={pendingRequests}
            empty="No re-download requests are waiting for an Administrator."
            columns={[
              {
                key: "unit",
                label: "Unit",
                render: (row) => unitLabel(row.unit),
              },
              { key: "requested_by", label: "Requested by" },
              {
                key: "requested_at",
                label: "Requested",
                render: (row) => formatDateTime(row.requested_at),
              },
              { key: "reason", label: "Reason" },
              {
                key: "download_count",
                label: "Downloads",
              },
              {
                key: "actions",
                label: "",
                render: (row) =>
                  row.requested_by_id === currentUserId ? (
                    <span className="hint">
                      Another Administrator must decide your own request.
                    </span>
                  ) : (
                    <div className="btn-row">
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => {
                          setDecisionNote("");
                          setDecision({ row, approve: true });
                        }}
                        disabled={Boolean(busy)}
                      >
                        Approve
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setDecisionNote("");
                          setDecision({ row, approve: false });
                        }}
                        disabled={Boolean(busy)}
                      >
                        Decline
                      </Button>
                    </div>
                  ),
              },
            ]}
          />
        </Card>
      )}

      {isAdministrator && (
        <Card title="Registered unit installations">
          <Table
            rows={installations}
            empty="No unit has downloaded the desktop installer yet."
            columns={[
              {
                key: "unit",
                label: "Unit",
                render: (row) => unitLabel(row.unit),
              },
              {
                key: "status",
                label: "Status",
                render: (row) => (
                  <Badge tone={STATUS_TONES[row.status] ?? "muted"}>
                    {row.status_label}
                  </Badge>
                ),
              },
              { key: "download_count", label: "Downloads" },
              {
                key: "downloaded_at",
                label: "First download",
                render: (row) => formatDateTime(row.downloaded_at),
              },
              {
                key: "last_downloaded_at",
                label: "Last download",
                render: (row) =>
                  row.last_downloaded_at
                    ? `${row.last_downloaded_by || "—"} · ${formatDateTime(
                        row.last_downloaded_at
                      )}`
                    : "—",
              },
            ]}
          />
        </Card>
      )}

      {requestOpen && (
        <Modal
          title="Request installer re-download"
          onClose={() => setRequestOpen(false)}
          footer={
            <div className="btn-row">
              <Button
                type="button"
                variant="ghost"
                onClick={() => setRequestOpen(false)}
                disabled={Boolean(busy)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                onClick={submitRequest}
                disabled={Boolean(busy) || !requestReason.trim()}
              >
                {busy === "request" ? "Sending…" : "Send request"}
              </Button>
            </div>
          }
        >
          <p>
            The Administrator will review why {unitLabel(unit)} needs another
            copy. The download link stays locked until the request is approved.
          </p>
          <Field label="Reason for the re-download" required>
            <Textarea
              value={requestReason}
              onChange={(event) => setRequestReason(event.target.value)}
              placeholder="e.g. Armory workstation replaced after a hardware failure."
            />
          </Field>
        </Modal>
      )}

      {decision && (
        <Modal
          title={
            decision.approve
              ? "Approve installer re-download"
              : "Decline installer re-download"
          }
          onClose={() => setDecision(null)}
          footer={
            <div className="btn-row">
              <Button
                type="button"
                variant="ghost"
                onClick={() => setDecision(null)}
                disabled={Boolean(busy)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant={decision.approve ? "primary" : "danger"}
                onClick={submitDecision}
                disabled={Boolean(busy)}
              >
                {busy === "decision"
                  ? "Recording…"
                  : decision.approve
                    ? "Approve once"
                    : "Decline request"}
              </Button>
            </div>
          }
        >
          <p>
            {unitLabel(decision.row.unit)} · requested by{" "}
            {decision.row.requested_by || "the Logistics Officer"}.
          </p>
          <p className="hint">Reason: {decision.row.reason}</p>
          <Field
            label={
              decision.approve
                ? "Approval note (optional)"
                : "Reason for declining (optional)"
            }
          >
            <Textarea
              value={decisionNote}
              onChange={(event) => setDecisionNote(event.target.value)}
            />
          </Field>
        </Modal>
      )}
    </>
  );
}
