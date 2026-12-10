import { FormEvent, useEffect, useState } from "react"
import { api, ReportSchedule } from "../api"

interface Props {
  role: string
  username: string
}

export function ReportsView({ role, username }: Props) {
  const [schedules, setSchedules] = useState<ReportSchedule[]>([])
  const [id, setId] = useState("")
  const [recipientRef, setRecipientRef] = useState("KV_REPORT_RECIPIENTS")
  const [recurrence, setRecurrence] = useState("daily@08:00")
  const [timezone, setTimezone] = useState("UTC")
  const [notice, setNotice] = useState("")

  const isAdmin = role === "admin"

  function reload() {
    api
      .schedules()
      .then(setSchedules)
      .catch((err: Error) => setNotice(err.message))
  }

  useEffect(reload, [])

  async function handleCreate(e: FormEvent) {
    e.preventDefault()
    setNotice("")
    try {
      await api.createSchedule({
        id,
        owner: username,
        recipient_ref: recipientRef,
        recurrence,
        timezone,
        filters: { status: "violation" },
      })
      setId("")
      setNotice("Report schedule created.")
      reload()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to create schedule")
    }
  }

  return (
    <section>
      <h2>Reports &amp; Scheduled Exports</h2>
      {notice && <div className="notice">{notice}</div>}

      <div className="panel">
        <h3>Immediate CSV Exports</h3>
        <div className="filters">
          <button className="primary" onClick={() => api.downloadCsv("events", {})}>
            Download Events CSV
          </button>
          <button className="primary" onClick={() => api.downloadCsv("counts", {})}>
            Download Counts CSV
          </button>
        </div>
      </div>

      {isAdmin && (
        <form className="panel inline-form" onSubmit={handleCreate}>
          <strong>New Email Schedule</strong>
          <input value={id} onChange={(e) => setId(e.target.value)} placeholder="shift-summary" required />
          <input value={recipientRef} onChange={(e) => setRecipientRef(e.target.value)} placeholder="KV_REPORT_RECIPIENTS" required />
          <input value={recurrence} onChange={(e) => setRecurrence(e.target.value)} placeholder="daily@08:00" required />
          <input value={timezone} onChange={(e) => setTimezone(e.target.value)} placeholder="UTC" required />
          <button type="submit" className="primary">Create</button>
        </form>
      )}

      <table>
        <thead>
          <tr><th>ID</th><th>Owner</th><th>Channel</th><th>Recurrence</th><th>Timezone</th><th>Filters</th><th>Enabled</th></tr>
        </thead>
        <tbody>
          {schedules.map((row) => (
            <tr key={row.id}>
              <td>{row.id}</td>
              <td>{row.owner}</td>
              <td>{row.channel}</td>
              <td>{row.recurrence}</td>
              <td>{row.timezone}</td>
              <td><code>{row.filters_json}</code></td>
              <td>
                {isAdmin ? (
                  <button
                    onClick={async () => {
                      await api.patchSchedule(row.id, { enabled: !row.enabled })
                      reload()
                    }}
                  >
                    {row.enabled ? "Enabled (pause)" : "Paused (resume)"}
                  </button>
                ) : (
                  row.enabled ? "yes" : "no"
                )}
              </td>
            </tr>
          ))}
          {schedules.length === 0 && (
            <tr><td colSpan={7} className="muted">No report schedules configured.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
