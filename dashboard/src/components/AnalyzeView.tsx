import { ChangeEvent, DragEvent, FormEvent, useEffect, useRef, useState } from "react"
import { api, Camera, LiveStreamFrame, MediaAnalysisResult } from "../api"

interface Props {
  cameras: Camera[]
  role: string
  onProcessed: () => void
}

interface LiveEventLogItem {
  kind: "ppe" | "count"
  text: string
  time: string
}

export function AnalyzeView({ cameras, role, onProcessed }: Props) {
  const canPersist = role === "reviewer" || role === "admin"
  const [cameraId, setCameraId] = useState(cameras[0]?.id ?? "cam-pilot-01")
  const [sampleFps, setSampleFps] = useState(3)
  const [liveMode, setLiveMode] = useState(true)
  const [persist, setPersist] = useState(canPersist)
  const [file, setFile] = useState<File | null>(null)
  const [localPreview, setLocalPreview] = useState<string>("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [liveFrame, setLiveFrame] = useState<LiveStreamFrame | null>(null)
  const [liveLog, setLiveLog] = useState<LiveEventLogItem[]>([])
  const [result, setResult] = useState<MediaAnalysisResult | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!cameraId && cameras[0]) setCameraId(cameras[0].id)
  }, [cameras, cameraId])

  useEffect(() => {
    if (!file) {
      setLocalPreview("")
      return
    }
    const url = URL.createObjectURL(file)
    setLocalPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  function selectFile(picked: File | null) {
    abortRef.current?.abort()
    setError("")
    setResult(null)
    setLiveFrame(null)
    setLiveLog([])
    setFile(picked)
  }

  function handleFileInput(e: ChangeEvent<HTMLInputElement>) {
    selectFile(e.target.files?.[0] ?? null)
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    selectFile(e.dataTransfer.files?.[0] ?? null)
  }

  function handleStop() {
    abortRef.current?.abort()
    setBusy(false)
  }

  const isVideo = file
    ? file.type.startsWith("video/") || /\.(mp4|avi|mov|mkv|webm)$/i.test(file.name)
    : false

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!file) return
    abortRef.current?.abort()
    setBusy(true)
    setError("")
    setResult(null)
    setLiveFrame(null)
    setLiveLog([])

    const shouldPersist = canPersist ? persist : false
    try {
      if (isVideo && liveMode) {
        const controller = new AbortController()
        abortRef.current = controller
        await api.analyzeMediaStream(
          file,
          { camera_id: cameraId, sample_fps: sampleFps, max_frames: 90, persist: shouldPersist },
          {
            onFrame: (frame) => {
              setLiveFrame(frame)
              const entries: LiveEventLogItem[] = []
              for (const ce of frame.new_compliance_events) {
                entries.push({
                  kind: "ppe",
                  text: `${ce.track_id} · ${ce.item} -> ${ce.status} (${Math.round(ce.confidence * 100)}%)`,
                  time: `${frame.timestamp_sec.toFixed(1)}s`,
                })
              }
              for (const cnt of frame.new_count_events) {
                entries.push({
                  kind: "count",
                  text: `+${cnt.count} ${cnt.class_name} (${cnt.mode} / ${cnt.direction})`,
                  time: `${frame.timestamp_sec.toFixed(1)}s`,
                })
              }
              if (entries.length > 0) {
                setLiveLog((prev) => [...entries, ...prev].slice(0, 30))
              }
            },
            onComplete: (finalResult) => {
              setResult(finalResult)
              if (shouldPersist) onProcessed()
            },
          },
          controller.signal
        )
      } else {
        const res = await api.analyzeMedia(file, {
          camera_id: cameraId,
          sample_fps: sampleFps,
          persist: shouldPersist,
        })
        setResult(res)
        if (shouldPersist) onProcessed()
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setError("Live detection stream stopped by user.")
      } else {
        setError(err instanceof Error ? err.message : "Media processing failed")
      }
    } finally {
      abortRef.current = null
      setBusy(false)
    }
  }

  const progressPct =
    liveFrame && liveFrame.total_frames > 0
      ? Math.min(100, Math.round((liveFrame.frame_index / liveFrame.total_frames) * 100))
      : 0

  return (
    <section>
      <h2>Analyze Image or Live Video Detection</h2>
      <p className="muted">
        Upload a kitchen image (JPG, PNG, WEBP) or video clip (MP4, AVI, MOV, MKV, WEBM). Videos
        stream live frame-by-frame bounding boxes, person/utensil tracks, and running line-crossing
        counts in real time.
      </p>

      <form className="panel" onSubmit={handleSubmit}>
        <div
          className="dropzone"
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
        >
          <input
            id="media-upload-input"
            type="file"
            accept="image/*,video/*,.mp4,.avi,.mov,.mkv,.webm,.jpg,.jpeg,.png,.webp"
            onChange={handleFileInput}
          />
          <p className="muted">
            {file
              ? `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`
              : "Drag & drop an image or video here, or click Choose File above."}
          </p>
          {localPreview && !liveFrame && !result && (
            <div className="upload-preview">
              {isVideo ? (
                <video src={localPreview} controls muted />
              ) : (
                <img src={localPreview} alt="Selected upload preview" />
              )}
            </div>
          )}
        </div>

        <div className="filters">
          <label>
            Target Camera
            <select value={cameraId} onChange={(e) => setCameraId(e.target.value)}>
              {cameras.map((cam) => (
                <option key={cam.id} value={cam.id}>
                  {cam.name} ({cam.id})
                </option>
              ))}
            </select>
          </label>
          <label>
            Video Sample FPS
            <input
              type="number"
              min={0.5}
              max={15}
              step={0.5}
              value={sampleFps}
              onChange={(e) => setSampleFps(Number(e.target.value))}
            />
          </label>
          {isVideo && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={liveMode}
                onChange={(e) => setLiveMode(e.target.checked)}
              />
              Live frame-by-frame detection stream
            </label>
          )}
          {canPersist && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={persist}
                onChange={(e) => setPersist(e.target.checked)}
              />
              Save emitted events &amp; counts to dashboard
            </label>
          )}
        </div>

        <div className="filters">
          <button type="submit" className="primary" disabled={!file || busy}>
            {busy
              ? isVideo && liveMode
                ? "Streaming live detection..."
                : "Processing media..."
              : isVideo && liveMode
                ? "Start Live Video Detection"
                : "Process Image / Video"}
          </button>
          {busy && isVideo && liveMode && (
            <button type="button" onClick={handleStop}>
              Stop Stream
            </button>
          )}
        </div>
      </form>

      {error && <div className="banner error">{error}</div>}

      {liveFrame && (
        <div className="panel live-stage">
          <div className="section-header">
            <div className="header-actions">
              <span className={`badge ${busy ? "violation" : "compliant"}`}>
                {busy ? "LIVE" : "COMPLETED"}
              </span>
              <strong>
                Frame {liveFrame.frame_index} / {liveFrame.total_frames} ({liveFrame.timestamp_sec.toFixed(1)}s)
              </strong>
            </div>
            <span className="muted">
              Sharpness: {liveFrame.sharpness} · People in frame: {liveFrame.people.length} · Utensils: {liveFrame.utensils_in_frame}
            </span>
          </div>

          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${progressPct}%` }} />
          </div>

          <div className="grid-2">
            <div className="evidence-box">
              <img
                src={`data:image/jpeg;base64,${liveFrame.image_b64}`}
                alt="Live detection frame"
              />
            </div>

            <div>
              <h4>Live Running Counts</h4>
              <div className="cards">
                {Object.keys(liveFrame.running_counts).length === 0 ? (
                  <div className="card">
                    <span>Crossings so far</span>
                    <strong>0</strong>
                  </div>
                ) : (
                  Object.entries(liveFrame.running_counts).map(([cls, cnt]) => (
                    <div className="card" key={cls}>
                      <span>{cls}</span>
                      <strong>{cnt}</strong>
                    </div>
                  ))
                )}
              </div>

              <h4 style={{ marginTop: 14 }}>Active People in Current Frame</h4>
              {liveFrame.people.length === 0 ? (
                <p className="muted">No people detected in this frame.</p>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Track</th>
                      <th>Hair Cover</th>
                      <th>Gloves</th>
                      <th>Mask</th>
                    </tr>
                  </thead>
                  <tbody>
                    {liveFrame.people.map((p) => (
                      <tr key={p.track_id}>
                        <td>{p.track_id}</td>
                        <td><span className="badge unclear">{p.ppe.hair_cover?.state ?? "not_assessable"}</span></td>
                        <td><span className="badge unclear">{p.ppe.gloves?.state ?? "not_assessable"}</span></td>
                        <td><span className="badge unclear">{p.ppe.mask?.state ?? "not_assessable"}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              <h4>Live Event Feed</h4>
              {liveLog.length === 0 ? (
                <p className="muted">Listening for crossing &amp; compliance events...</p>
              ) : (
                <ul className="compact-list">
                  {liveLog.map((entry, idx) => (
                    <li key={idx}>
                      <span className={`badge ${entry.kind === "ppe" ? "violation" : "compliant"}`}>
                        {entry.time}
                      </span>{" "}
                      {entry.text}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}

      {result && (
        <div className="analysis-results">
          <div className="panel section-header">
            <div>
              <strong>{result.model_version}</strong>
              <div className="muted">{result.disclaimer}</div>
            </div>
            <div className="header-actions">
              {result.annotated_video_url && (
                <a
                  className="button-link primary"
                  href={`${api.baseUrl}${result.annotated_video_url}`}
                  download
                >
                  Download Processed Video (.mp4)
                </a>
              )}
              {result.annotated_preview_url && (
                <a
                  className="button-link"
                  href={`${api.baseUrl}${result.annotated_preview_url}&download=1`}
                  download
                >
                  Download Frame (.jpg)
                </a>
              )}
            </div>
          </div>

          <div className="cards">
            <div className="card">
              <span>Media &amp; Resolution</span>
              <strong>
                {result.width}x{result.height}
              </strong>
              <span className="muted">
                {result.media_type} · {result.frames_processed} frame(s)
              </span>
            </div>
            <div className="card">
              <span>Camera Feasibility Gate</span>
              <strong>
                <span className={`badge ${result.feasibility_passed ? "compliant" : "unclear"}`}>
                  {result.feasibility_passed ? "PASS" : "REVIEW"}
                </span>
              </strong>
              <span className="muted">Sharpness: {result.sharpness_median}</span>
            </div>
            <div className="card">
              <span>People Tracked</span>
              <strong>{result.people_detected}</strong>
              <span className="muted">Persisted PPE events: {result.persisted_compliance}</span>
            </div>
            <div className="card">
              <span>Utensil Candidates</span>
              <strong>{result.utensils_detected}</strong>
              <span className="muted">Persisted counts: {result.persisted_counts}</span>
            </div>
          </div>

          {result.feasibility_notes.length > 0 && (
            <div className="banner">
              <strong>Camera gate notes:</strong> {result.feasibility_notes.join(" · ")}
            </div>
          )}

          {!liveFrame && (
            <div className="grid-2">
              <div className="panel">
                <h3>Annotated Output Frame</h3>
                {result.annotated_preview_url ? (
                  <div className="evidence-box">
                    <img
                      src={`${api.baseUrl}${result.annotated_preview_url}`}
                      alt="Annotated detection output"
                    />
                  </div>
                ) : (
                  <p className="muted">No preview generated.</p>
                )}
              </div>

              <div className="panel">
                <h3>Emitted Utensil Counts ({result.count_events.length})</h3>
                {result.count_events.length === 0 ? (
                  <p className="muted">No utensil crossings/snapshots emitted.</p>
                ) : (
                  <table>
                    <thead>
                      <tr>
                        <th>Class</th>
                        <th>Mode</th>
                        <th>Direction</th>
                        <th>Count</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.count_events.map((c, idx) => (
                        <tr key={`${c.class_name}-${idx}`}>
                          <td>{c.class_name}</td>
                          <td>{c.mode}</td>
                          <td>{c.direction}</td>
                          <td>{c.count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
