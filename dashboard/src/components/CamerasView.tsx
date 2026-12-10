import { FormEvent, MouseEvent, useEffect, useState } from "react"
import { api, Camera, CameraConfig, CameraHealth, Site } from "../api"

interface Props {
  cameras: Camera[]
  sites: Site[]
  role: string
  onRefresh: () => void
}

type Point2D = [number, number]

export function CamerasView({ cameras, sites, role, onRefresh }: Props) {
  const [selectedId, setSelectedId] = useState(cameras[0]?.id ?? "")
  const [health, setHealth] = useState<CameraHealth[]>([])
  const [configs, setConfigs] = useState<CameraConfig[]>([])
  const [roiMode, setRoiMode] = useState<"line_crossing" | "zone_entry" | "zone_occupancy">("line_crossing")
  const [roiClass, setRoiClass] = useState("cup")
  const [roiDirection, setRoiDirection] = useState<"positive" | "negative" | "both">("positive")
  const [configVersion, setConfigVersion] = useState("rules-v2")
  const [points, setPoints] = useState<Point2D[]>([[80, 180], [560, 180]])
  const [newCamId, setNewCamId] = useState("")
  const [newCamName, setNewCamName] = useState("")
  const [notice, setNotice] = useState("")

  const isAdmin = role === "admin"

  useEffect(() => {
    if (!selectedId && cameras.length > 0) setSelectedId(cameras[0].id)
  }, [cameras, selectedId])

  useEffect(() => {
    if (!selectedId) return
    Promise.all([api.cameraHealth(selectedId), api.cameraConfigs(selectedId)])
      .then(([h, c]) => {
        setHealth(h)
        setConfigs(c)
      })
      .catch((err: Error) => setNotice(err.message))
  }, [selectedId])

  function handleCanvasClick(e: MouseEvent<SVGSVGElement>) {
    if (!isAdmin) return
    const rect = e.currentTarget.getBoundingClientRect()
    const x = Math.round(((e.clientX - rect.left) / rect.width) * 640)
    const y = Math.round(((e.clientY - rect.top) / rect.height) * 360)
    if (roiMode === "line_crossing") {
      setPoints((prev) => (prev.length >= 2 ? [[x, y]] : [...prev, [x, y]]))
    } else {
      setPoints((prev) => [...prev, [x, y]])
    }
  }

  async function saveRoiConfig(e: FormEvent) {
    e.preventDefault()
    if (!selectedId) return
    const countingRule =
      roiMode === "line_crossing"
        ? { mode: roiMode, line: points.slice(0, 2), direction: roiDirection, stability_seconds: 0.5 }
        : { mode: roiMode, polygon: points, dwell_seconds: 1.0, bucket_seconds: 900 }
    try {
      await api.createCameraConfig(selectedId, {
        version: configVersion,
        rules: { counting: { [roiClass]: countingRule } },
        active: true,
      })
      const updated = await api.cameraConfigs(selectedId)
      setConfigs(updated)
      setNotice(`Saved versioned config ${configVersion} for ${selectedId}.`)
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to save config")
    }
  }

  async function addCamera(e: FormEvent) {
    e.preventDefault()
    if (!sites[0]) return
    try {
      await api.createCamera({
        id: newCamId,
        site_id: sites[0].id,
        name: newCamName,
        resolution: "1280x720",
        fps: 15,
      })
      setNewCamId("")
      setNewCamName("")
      setNotice(`Registered camera ${newCamId}.`)
      onRefresh()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to create camera")
    }
  }

  return (
    <section>
      <h2>Cameras &amp; ROI Configuration</h2>
      {notice && <div className="notice">{notice}</div>}

      <table>
        <thead>
          <tr><th>ID</th><th>Name</th><th>Active</th><th>Resolution</th><th>FPS</th><th>Action</th></tr>
        </thead>
        <tbody>
          {cameras.map((cam) => (
            <tr key={cam.id} className={selectedId === cam.id ? "selected-row" : ""}>
              <td>{cam.id}</td>
              <td>{cam.name}</td>
              <td><span className={`badge ${cam.active ? "compliant" : "unclear"}`}>{cam.active ? "active" : "inactive"}</span></td>
              <td>{cam.resolution ?? "-"}</td>
              <td>{cam.fps ?? "-"}</td>
              <td>
                <button onClick={() => setSelectedId(cam.id)}>Inspect</button>
                {isAdmin && (
                  <button
                    onClick={async () => {
                      await api.updateCamera(cam.id, { active: !cam.active })
                      onRefresh()
                    }}
                  >
                    {cam.active ? "Disable" : "Enable"}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {isAdmin && (
        <form className="panel inline-form" onSubmit={addCamera}>
          <strong>Register Camera</strong>
          <input value={newCamId} onChange={(e) => setNewCamId(e.target.value)} placeholder="cam-prep-02" required />
          <input value={newCamName} onChange={(e) => setNewCamName(e.target.value)} placeholder="Prep line B" required />
          <button type="submit" className="primary">Add Camera</button>
        </form>
      )}

      {selectedId && (
        <div className="grid-2">
          <div className="panel">
            <h3>Interactive ROI Editor ({selectedId})</h3>
            <p className="muted">
              {isAdmin
                ? "Click the frame canvas to place line endpoints (2 pts) or zone polygon vertices (>= 3 pts)."
                : "Admin role required to modify camera ROI rules."}
            </p>
            <svg viewBox="0 0 640 360" className="roi-canvas" onClick={handleCanvasClick}>
              <rect width="640" height="360" fill="#0f172a" />
              {roiMode === "line_crossing" && points.length === 2 && (
                <line x1={points[0][0]} y1={points[0][1]} x2={points[1][0]} y2={points[1][1]} stroke="#22c55e" strokeWidth="3" />
              )}
              {roiMode !== "line_crossing" && points.length >= 3 && (
                <polygon
                  points={points.map(([x, y]) => `${x},${y}`).join(" ")}
                  fill="rgba(59,130,246,0.25)"
                  stroke="#3b82f6"
                  strokeWidth="2"
                />
              )}
              {points.map(([x, y], i) => (
                <circle key={i} cx={x} cy={y} r="5" fill="#f59e0b" />
              ))}
            </svg>
            {isAdmin && (
              <form className="stack-form" onSubmit={saveRoiConfig}>
                <div className="filters">
                  <select value={roiClass} onChange={(e) => setRoiClass(e.target.value)}>
                    <option value="cup">cup</option>
                    <option value="plate">plate</option>
                  </select>
                  <select
                    value={roiMode}
                    onChange={(e) => {
                      const next = e.target.value as "line_crossing" | "zone_entry" | "zone_occupancy"
                      setRoiMode(next)
                      setPoints(next === "line_crossing" ? [[80, 180], [560, 180]] : [[140, 80], [500, 80], [500, 280], [140, 280]])
                    }}
                  >
                    <option value="line_crossing">line_crossing</option>
                    <option value="zone_entry">zone_entry</option>
                    <option value="zone_occupancy">zone_occupancy</option>
                  </select>
                  {roiMode === "line_crossing" && (
                    <select value={roiDirection} onChange={(e) => setRoiDirection(e.target.value as "positive" | "negative" | "both")}>
                      <option value="positive">positive</option>
                      <option value="negative">negative</option>
                      <option value="both">both</option>
                    </select>
                  )}
                  <input value={configVersion} onChange={(e) => setConfigVersion(e.target.value)} placeholder="rules-v2" required />
                </div>
                <div className="filters">
                  <button type="button" onClick={() => setPoints([])}>Clear Points</button>
                  <button type="submit" className="primary">Save Versioned Rule</button>
                </div>
              </form>
            )}
          </div>

          <div className="panel">
            <h3>Health History &amp; Config Versions</h3>
            <h4>Recent Health Transitions</h4>
            <ul className="compact-list">
              {health.slice(0, 6).map((h, i) => (
                <li key={i}>
                  <span className={`badge ${h.state === "online" ? "compliant" : "violation"}`}>{h.state}</span>{" "}
                  {new Date(h.occurred_at).toLocaleString()} {h.reason ? `— ${h.reason}` : ""}
                </li>
              ))}
            </ul>
            <h4>Rule Versions</h4>
            <ul className="compact-list">
              {configs.map((cfg) => (
                <li key={cfg.id}>
                  <strong>{cfg.version}</strong> {cfg.active ? "(active)" : "(archived)"} ·{" "}
                  <code>{cfg.rules_json}</code>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  )
}
