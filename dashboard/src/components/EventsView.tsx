import { FormEvent, useEffect, useState } from "react"
import { api, Camera, ComplianceEvent, EvidenceMetadata } from "../api"

interface Props {
  cameras: Camera[]
  role: string
  username: string
  onReviewed: () => void
}

export function EventsView({ cameras, role, username, onReviewed }: Props) {
  const [cameraId, setCameraId] = useState("")
  const [item, setItem] = useState("")
  const [statusFilter, setStatusFilter] = useState("")
  const [page, setPage] = useState(1)
  const [events, setEvents] = useState<ComplianceEvent[]>([])
  const [total, setTotal] = useState(0)
  const [selected, setSelected] = useState<ComplianceEvent | null>(null)
  const [evidence, setEvidence] = useState<EvidenceMetadata | null>(null)
  const [evidenceNote, setEvidenceNote] = useState("")
  const [disposition, setDisposition] = useState("correct")
  const [reason, setReason] = useState("")
  const [message, setMessage] = useState("")
  const pageSize = 20

  const canReview = role === "reviewer" || role === "admin"

  useEffect(() => {
    api
      .events({
        camera_id: cameraId || undefined,
        item: item || undefined,
        status: statusFilter || undefined,
        page,
        page_size: pageSize,
      })
      .then((res) => {
        setEvents(res.items)
        setTotal(res.total)
      })
      .catch((err: Error) => setMessage(err.message))
  }, [cameraId, item, statusFilter, page])

  useEffect(() => {
    setEvidence(null)
    setEvidenceNote("")
    if (!selected?.evidence_key) return
    api
      .evidenceMetadata(selected.evidence_key)
      .then(setEvidence)
      .catch((err: Error) => setEvidenceNote(err.message))
  }, [selected])

  async function submitReview(e: FormEvent) {
    e.preventDefault()
    if (!selected) return
    setMessage("")
    try {
      const updated = await api.reviewEvent(selected.id, {
        reviewer: username,
        disposition,
        reason: reason || undefined,
      })
      setSelected(updated)
      setEvents((prev) => prev.map((row) => (row.id === updated.id ? updated : row)))
      setReason("")
      setMessage("Review saved and audited.")
      onReviewed()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Failed to save review")
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  return (
    <section>
      <div className="section-header">
        <h2>Compliance Events ({total})</h2>
        <button
          onClick={() =>
            api.downloadCsv("events", {
              camera_id: cameraId || undefined,
              item: item || undefined,
              status: statusFilter || undefined,
            })
          }
        >
          Export Filtered CSV
        </button>
      </div>

      <div className="filters">
        <select value={cameraId} onChange={(e) => { setCameraId(e.target.value); setPage(1) }}>
          <option value="">All cameras</option>
          {cameras.map((cam) => (
            <option key={cam.id} value={cam.id}>{cam.name} ({cam.id})</option>
          ))}
        </select>
        <select value={item} onChange={(e) => { setItem(e.target.value); setPage(1) }}>
          <option value="">All PPE items</option>
          <option value="hair_cover">hair_cover</option>
          <option value="gloves">gloves</option>
          <option value="mask">mask</option>
        </select>
        <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(1) }}>
          <option value="">All statuses</option>
          <option value="violation">violation</option>
          <option value="compliant">compliant</option>
          <option value="unclear">unclear</option>
        </select>
      </div>

      {message && <div className="notice">{message}</div>}

      <div className={selected ? "split-layout" : ""}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Camera</th>
                <th>Item</th>
                <th>Status</th>
                <th>Confidence</th>
                <th>Review</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr
                  key={event.id}
                  className={selected?.id === event.id ? "selected-row" : "clickable"}
                  onClick={() => setSelected(event)}
                >
                  <td>{new Date(event.occurred_at).toLocaleString()}</td>
                  <td>{event.camera_id}</td>
                  <td>{event.item}</td>
                  <td><span className={`badge ${event.status}`}>{event.status}</span></td>
                  <td>{(event.confidence * 100).toFixed(0)}%</td>
                  <td><span className={`badge ${event.review_state}`}>{event.review_state}</span></td>
                </tr>
              ))}
              {events.length === 0 && (
                <tr><td colSpan={6} className="muted">No events match current filters.</td></tr>
              )}
            </tbody>
          </table>

          <div className="pager">
            <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Prev</button>
            <span>Page {page} / {totalPages}</span>
            <button disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </div>

        {selected && (
          <aside className="panel drawer">
            <div className="section-header">
              <h3>Event Detail</h3>
              <button onClick={() => setSelected(null)}>Close</button>
            </div>
            <dl className="meta-list">
              <dt>Event ID</dt><dd><code>{selected.id.slice(0, 18)}…</code></dd>
              <dt>Camera</dt><dd>{selected.camera_id}</dd>
              <dt>Track (ephemeral)</dt><dd>{selected.track_id}</dd>
              <dt>Item / Status</dt>
              <dd>{selected.item} — <span className={`badge ${selected.status}`}>{selected.status}</span></dd>
              <dt>Model / Config</dt><dd>{selected.model_version} / {selected.config_version}</dd>
              <dt>Review State</dt><dd>{selected.review_state}</dd>
            </dl>

            <div className="evidence-box">
              <h4>Evidence Snapshot</h4>
              {evidence ? (
                <figure>
                  <img src={`${api.baseUrl}${evidence.content_url}`} alt="Violation evidence" />
                  <figcaption className="muted">
                    Expires in {evidence.expires_in}s · SHA-256 {evidence.sha256.slice(0, 12)}…
                  </figcaption>
                </figure>
              ) : (
                <p className="muted">
                  {selected.evidence_key
                    ? evidenceNote || "No binary snapshot stored for this key yet."
                    : "No evidence attached (policy: violations only)."}
                </p>
              )}
            </div>

            {canReview ? (
              <form className="stack-form" onSubmit={submitReview}>
                <h4>Submit Review Disposition</h4>
                <label>
                  Disposition
                  <select value={disposition} onChange={(e) => setDisposition(e.target.value)}>
                    <option value="correct">correct</option>
                    <option value="incorrect">incorrect (false positive)</option>
                    <option value="unclear">unclear</option>
                  </select>
                </label>
                <label>
                  Reason
                  <input
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Optional reviewer notes"
                  />
                </label>
                <button type="submit" className="primary">Save Review</button>
              </form>
            ) : (
              <p className="muted">Sign in as a reviewer or admin to record dispositions.</p>
            )}
          </aside>
        )}
      </div>
    </section>
  )
}
