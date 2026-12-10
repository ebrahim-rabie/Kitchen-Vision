import { FormEvent, useState } from "react"
import { api, AuthSession } from "../api"

interface Props {
  onLogin: (session: AuthSession) => void
}

export function LoginView({ onLogin }: Props) {
  const [username, setUsername] = useState("admin")
  const [password, setPassword] = useState("admin123")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError("")
    setBusy(true)
    try {
      const session = await api.login(username, password)
      onLogin(session)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-shell">
      <form className="panel login-card" onSubmit={handleSubmit}>
        <h1>Kitchen Vision</h1>
        <p className="muted">Assistive PPE &amp; Utensil Monitoring Console</p>
        {error && <div className="banner error">{error}</div>}
        <label>
          Username
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Signing in..." : "Sign in"}
        </button>
        <div className="hint">
          Local dev demo users: <code>admin/admin123</code>, <code>reviewer/reviewer123</code>,{" "}
          <code>viewer/viewer123</code>
        </div>
      </form>
    </div>
  )
}
