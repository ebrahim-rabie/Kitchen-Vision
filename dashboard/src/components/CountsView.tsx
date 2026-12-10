import { useEffect, useState } from "react"
import { api, Camera, CountSummary } from "../api"

interface Props {
  cameras: Camera[]
}

export function CountsView({ cameras }: Props) {
  const [cameraId, setCameraId] = useState("")
  const [className, setClassName] = useState("")
  const [bucket, setBucket] = useState("15m")
  const [rows, setRows] = useState<CountSummary[]>([])
  const [error, setError] = useState("")

  useEffect(() => {
    setError("")
    api
      .counts({
        camera_id: cameraId || undefined,
        class: className || undefined,
        bucket,
      })
      .then(setRows)
      .catch((err: Error) => setError(err.message))
  }, [cameraId, className, bucket])

  const maxCount = Math.max(1, ...rows.map((r) => r.count))

  return (
    <section>
      <div className="section-header">
        <h2>Utensil Counts</h2>
        <button
          onClick={() =>
            api.downloadCsv("counts", {
              camera_id: cameraId || undefined,
              class: className || undefined,
            })
          }
        >
          Export Counts CSV
        </button>
      </div>

      <div className="filters">
        <select value={cameraId} onChange={(e) => setCameraId(e.target.value)}>
          <option value="">All cameras</option>
          {cameras.map((cam) => (
            <option key={cam.id} value={cam.id}>{cam.name} ({cam.id})</option>
          ))}
        </select>
        <select value={className} onChange={(e) => setClassName(e.target.value)}>
          <option value="">All utensil classes</option>
          <option value="cup">cup</option>
          <option value="plate">plate</option>
          <option value="plate_stack">plate_stack</option>
        </select>
        <select value={bucket} onChange={(e) => setBucket(e.target.value)}>
          <option value="15m">15-minute buckets</option>
          <option value="1h">Hourly buckets</option>
          <option value="1d">Daily buckets</option>
        </select>
      </div>

      {error && <div className="banner error">{error}</div>}

      <div className="panel chart-panel">
        <h3>Time-Series Breakdown ({bucket})</h3>
        {rows.length === 0 ? (
          <p className="muted">No count buckets available for the selected filters.</p>
        ) : (
          <svg viewBox="0 0 640 180" className="bar-chart" role="img" aria-label="Utensil count chart">
            {rows.slice(-20).map((row, index, arr) => {
              const barWidth = Math.max(12, Math.floor(600 / Math.max(arr.length, 1)) - 6)
              const x = 20 + index * (barWidth + 6)
              const barHeight = Math.round((row.count / maxCount) * 120)
              const y = 145 - barHeight
              return (
                <g key={`${row.camera_id}-${row.class_name}-${row.bucket_start}-${index}`}>
                  <rect x={x} y={y} width={barWidth} height={barHeight} rx={3} fill="#3b82f6" />
                  <text x={x + barWidth / 2} y={y - 4} textAnchor="middle" fill="#e8edf4" fontSize="10">
                    {row.count}
                  </text>
                  <text x={x + barWidth / 2} y={162} textAnchor="middle" fill="#9ca3af" fontSize="9">
                    {row.class_name}
                  </text>
                </g>
              )
            })}
          </svg>
        )}
      </div>

      <table>
        <thead>
          <tr>
            <th>Bucket Start</th>
            <th>Camera</th>
            <th>Class</th>
            <th>Semantic Mode</th>
            <th>Count</th>
            <th>Uncertain</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.camera_id}-${row.class_name}-${row.bucket_start}-${index}`}>
              <td>{new Date(row.bucket_start).toLocaleString()}</td>
              <td>{row.camera_id}</td>
              <td>{row.class_name}</td>
              <td><span className="badge neutral">{row.mode}</span></td>
              <td>{row.count}</td>
              <td>{row.uncertain_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
