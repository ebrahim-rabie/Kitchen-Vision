import { FormEvent, useEffect, useState } from "react"
import { api, AuditLog, ServiceTokenRecord, UserRecord } from "../api"

export function AdminView() {
  const [users, setUsers] = useState<UserRecord[]>([])
  const [tokens, setTokens] = useState<ServiceTokenRecord[]>([])
  const [audit, setAudit] = useState<AuditLog[]>([])
  const [newUser, setNewUser] = useState("")
  const [newPass, setNewPass] = useState("")
  const [newRole, setNewRole] = useState("reviewer")
  const [svcName, setSvcName] = useState("")
  const [svcScope, setSvcScope] = useState("ingest")
  const [revealedToken, setRevealedToken] = useState("")
  const [notice, setNotice] = useState("")

  function reload() {
    Promise.all([api.users(), api.serviceTokens(), api.auditLogs({ limit: 50 })])
      .then(([u, t, a]) => {
        setUsers(u)
        setTokens(t)
        setAudit(a)
      })
      .catch((err: Error) => setNotice(err.message))
  }

  useEffect(reload, [])

  async function handleCreateUser(e: FormEvent) {
    e.preventDefault()
    setNotice("")
    try {
      await api.createUser({ username: newUser, password: newPass, role: newRole })
      setNewUser("")
      setNewPass("")
      setNotice("User created.")
      reload()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to create user")
    }
  }

  async function handleCreateToken(e: FormEvent) {
    e.preventDefault()
    setNotice("")
    setRevealedToken("")
    try {
      const created = await api.createServiceToken({ name: svcName, scope: svcScope })
      setSvcName("")
      if (created.token) setRevealedToken(created.token)
      reload()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to create service token")
    }
  }

  return (
    <section>
      <h2>Admin &amp; Audit Console</h2>
      {notice && <div className="notice">{notice}</div>}
      {revealedToken && (
        <div className="banner">
          Copy this service token now (shown once): <code>{revealedToken}</code>
        </div>
      )}

      <div className="grid-2">
        <div className="panel">
          <h3>Users</h3>
          <form className="inline-form" onSubmit={handleCreateUser}>
            <input value={newUser} onChange={(e) => setNewUser(e.target.value)} placeholder="username" required />
            <input type="password" value={newPass} onChange={(e) => setNewPass(e.target.value)} placeholder="password (6+ chars)" required />
            <select value={newRole} onChange={(e) => setNewRole(e.target.value)}>
              <option value="viewer">viewer</option>
              <option value="reviewer">reviewer</option>
              <option value="admin">admin</option>
            </select>
            <button type="submit" className="primary">Add User</button>
          </form>
          <table>
            <thead><tr><th>Username</th><th>Role</th><th>Active</th></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}><td>{u.username}</td><td>{u.role}</td><td>{u.active ? "yes" : "no"}</td></tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="panel">
          <h3>Service Identities</h3>
          <form className="inline-form" onSubmit={handleCreateToken}>
            <input value={svcName} onChange={(e) => setSvcName(e.target.value)} placeholder="worker-cam-01" required />
            <select value={svcScope} onChange={(e) => setSvcScope(e.target.value)}>
              <option value="ingest">ingest</option>
              <option value="scheduler">scheduler</option>
              <option value="readonly">readonly</option>
            </select>
            <button type="submit" className="primary">Issue Token</button>
          </form>
          <table>
            <thead><tr><th>Name</th><th>Scope</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              {tokens.map((t) => (
                <tr key={t.id}>
                  <td>{t.name}</td>
                  <td>{t.scope}</td>
                  <td>{t.active ? "active" : "revoked"}</td>
                  <td>
                    {t.active && (
                      <button onClick={async () => { await api.revokeServiceToken(t.id); reload() }}>
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <h3>Audit Log (Latest 50)</h3>
        <table>
          <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Request ID</th></tr></thead>
          <tbody>
            {audit.map((row) => (
              <tr key={row.id}>
                <td>{new Date(row.occurred_at).toLocaleString()}</td>
                <td>{row.actor}</td>
                <td>{row.action}</td>
                <td><code>{row.target}</code></td>
                <td><code>{row.request_id?.slice(0, 12) ?? "-"}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
