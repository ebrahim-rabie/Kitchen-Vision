import { useCallback, useEffect, useState } from "react"
import {
  api,
  AuthSession,
  Camera,
  ComplianceEvent,
  CountSummary,
  loadSession,
  saveSession,
  Site,
} from "./api"
import { AdminView } from "./components/AdminView"
import { AnalyzeView } from "./components/AnalyzeView"
import { CamerasView } from "./components/CamerasView"
import { CountsView } from "./components/CountsView"
import { EventsView } from "./components/EventsView"
import { LoginView } from "./components/LoginView"
import { ReportsView } from "./components/ReportsView"

type Tab = "overview" | "analyze" | "events" | "counts" | "cameras" | "reports" | "admin"

export default function App() {
  const [session, setSession] = useState<AuthSession | null>(() => loadSession())
  const [tab, setTab] = useState<Tab>("overview")
  const [sites, setSites] = useState<Site[]>([])
  const [cameras, setCameras] = useState<Camera[]>([])
  const [events, setEvents] = useState<ComplianceEvent[]>([])
  const [counts, setCounts] = useState<CountSummary[]>([])
  const [ready, setReady] = useState(false)
  const [error, setError] = useState("")

  const refresh = useCallback(() => {
    if (!session) return
    setError("")
    Promise.all([api.ready(), api.sites(), api.cameras(), api.events({ page_size: 100 }), api.counts()])
      .then(([health, siteRows, cameraPage, eventPage, countRows]) => {
        setReady(health.status === "ready")
        setSites(siteRows)
        setCameras(cameraPage.items)
        setEvents(eventPage.items)
        setCounts(countRows)
      })
      .catch((reason: Error) => {
        setError(reason.message)
        if (reason.message.toLowerCase().includes("401") || reason.message.toLowerCase().includes("credential")) {
          saveSession(null)
          setSession(null)
        }
      })
  }, [session])

  useEffect(() => {
    refresh()
  }, [refresh])

  function handleLogin(next: AuthSession) {
    saveSession(next)
    setSession(next)
    setTab("overview")
  }

  function handleLogout() {
    saveSession(null)
    setSession(null)
  }

  if (!session) {
    return <LoginView onLogin={handleLogin} />
  }

  const tabs: Tab[] =
    session.role === "admin"
      ? ["overview", "analyze", "events", "counts", "cameras", "reports", "admin"]
      : ["overview", "analyze", "events", "counts", "cameras", "reports"]

  return (
    <div className="app">
      <header>
        <div>
          <h1>Kitchen Vision</h1>
          <span className="muted">Assistive PPE &amp; Utensil Monitoring</span>
        </div>
        <div className="header-actions">
          <span className={`status ${ready ? "ok" : "bad"}`}>
            {ready ? "API ready" : "API unavailable"}
          </span>
          <span className="user-pill">
            {session.username} <strong>({session.role})</strong>
          </span>
          <button onClick={refresh}>Refresh</button>
          <button onClick={handleLogout}>Sign out</button>
        </div>
      </header>

      {!ready && (
        <div className="banner">
          Camera or inference health is not current. Missing data is not zero violations.
        </div>
      )}
      {error && <div className="banner error">{error}</div>}

      <nav>
        {tabs.map((item) => (
          <button key={item} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>
            {item}
          </button>
        ))}
      </nav>

      <main>
        {tab === "overview" && <Overview cameras={cameras} events={events} counts={counts} />}
        {tab === "analyze" && (
          <AnalyzeView cameras={cameras} role={session.role} onProcessed={refresh} />
        )}
        {tab === "events" && (
          <EventsView
            cameras={cameras}
            role={session.role}
            username={session.username}
            onReviewed={refresh}
          />
        )}
        {tab === "counts" && <CountsView cameras={cameras} />}
        {tab === "cameras" && (
          <CamerasView cameras={cameras} sites={sites} role={session.role} onRefresh={refresh} />
        )}
        {tab === "reports" && <ReportsView role={session.role} username={session.username} />}
        {tab === "admin" && session.role === "admin" && <AdminView />}
      </main>
    </div>
  )
}

function Overview({
  cameras,
  events,
  counts,
}: {
  cameras: Camera[]
  events: ComplianceEvent[]
  counts: CountSummary[]
}) {
  const activeCameras = cameras.filter((c) => c.active).length
  const violations = events.filter((event) => event.status === "violation").length
  const unclear = events.filter((event) => event.status === "unclear").length
  const pendingReview = events.filter((event) => event.review_state === "pending").length
  const totalCount = counts.reduce((sum, row) => sum + row.count, 0)
  const unclearRate = events.length > 0 ? `${Math.round((unclear / events.length) * 100)}%` : "0%"

  return (
    <section>
      <h2>Overview</h2>
      <div className="cards">
        <Card label="Active cameras" value={`${activeCameras} / ${cameras.length}`} />
        <Card label="Violation events" value={violations} />
        <Card label="Unclear events" value={`${unclear} (${unclearRate})`} />
        <Card label="Pending review" value={pendingReview} />
        <Card label="Counted utensils" value={totalCount} />
      </div>
    </section>
  )
}

function Card({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="card">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}
