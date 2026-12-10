export interface AuthSession {
  access_token: string
  username: string
  role: string
  expires_in: number
}

export interface Site {
  id: number
  name: string
  timezone: string
  retention_days: number
}

export interface Camera {
  id: string
  site_id: number
  name: string
  active: boolean
  resolution: string | null
  fps: number | null
  sampling_profile: string | null
}

export interface CameraConfig {
  id: number
  camera_id: string
  version: string
  rules_json: string
  effective_at: string
  active: boolean
}

export interface CameraHealth {
  camera_id: string
  state: string
  occurred_at: string
  reason: string | null
}

export interface ComplianceEvent {
  id: string
  camera_id: string
  occurred_at: string
  track_id: string
  item: string
  status: string
  confidence: number
  model_version: string
  config_version: string
  evidence_key: string | null
  review_state: string
}

export interface EvidenceMetadata {
  opaque_key: string
  expires_in: number
  content_type: string
  byte_size: number
  sha256: string
  content_url: string
}

export interface CountSummary {
  camera_id: string
  class_name: string
  bucket_start: string
  count: number
  uncertain_count: number
  mode: string
}

export interface ReportSchedule {
  id: string
  owner: string
  channel: string
  recipient_ref: string
  timezone: string
  recurrence: string
  filters_json: string
  enabled: boolean
}

export interface AuditLog {
  id: number
  actor: string
  action: string
  target: string
  request_id: string | null
  occurred_at: string
}

export interface UserRecord {
  id: number
  username: string
  role: string
  active: boolean
  mfa_enabled: boolean
  created_at: string
}

export interface ServiceTokenRecord {
  id: string
  name: string
  scope: string
  active: boolean
  created_at: string
  last_used_at: string | null
  token?: string
}

export interface HealthStatus {
  status: string
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface EventFilters {
  camera_id?: string
  item?: string
  status?: string
  page?: number
  page_size?: number
}

export interface CountFilters {
  camera_id?: string
  class?: string
  bucket?: string
}

const baseUrl = import.meta.env.VITE_API_BASE_URL ?? ""
const STORAGE_KEY = "kv_auth_session"

export function loadSession(): AuthSession | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as AuthSession) : null
  } catch {
    return null
  }
}

export function saveSession(session: AuthSession | null): void {
  if (session) {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session))
  } else {
    sessionStorage.removeItem(STORAGE_KEY)
  }
}

function authHeaders(token?: string): Record<string, string> {
  const activeToken = token ?? loadSession()?.access_token
  if (activeToken) {
    return { Authorization: `Bearer ${activeToken}` }
  }
  return {}
}

function buildQuery(params: Record<string, string | number | undefined>): string {
  const qs = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      qs.set(key, String(value))
    }
  }
  const encoded = qs.toString()
  return encoded ? `?${encoded}` : ""
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    ...authHeaders(),
    ...(init.headers as Record<string, string> | undefined),
  }
  if (init.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json"
  }
  const response = await fetch(`${baseUrl}${path}`, { ...init, headers })
  if (!response.ok) {
    let detail = `Request failed (${response.status})`
    try {
      const body = (await response.json()) as { detail?: string }
      if (body.detail) detail = body.detail
    } catch {
      // keep status message
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

export const api = {
  baseUrl,
  live: () => request<HealthStatus>("/health/live"),
  ready: () => request<HealthStatus>("/health/ready"),

  login: (username: string, password: string) =>
    request<AuthSession>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),

  me: () => request<{ name: string; role: string; kind: string }>("/api/v1/auth/me"),

  sites: () => request<Site[]>("/api/v1/sites"),

  cameras: () => request<Page<Camera>>("/api/v1/cameras"),

  createCamera: (payload: {
    id: string
    site_id: number
    name: string
    rtsp_secret_ref?: string
    resolution?: string
    fps?: number
  }) =>
    request<Camera>("/api/v1/cameras", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateCamera: (cameraId: string, payload: Partial<Camera>) =>
    request<Camera>(`/api/v1/cameras/${encodeURIComponent(cameraId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  cameraHealth: (cameraId: string) =>
    request<CameraHealth[]>(`/api/v1/cameras/${encodeURIComponent(cameraId)}/health`),

  cameraConfigs: (cameraId: string) =>
    request<CameraConfig[]>(`/api/v1/cameras/${encodeURIComponent(cameraId)}/configs`),

  createCameraConfig: (
    cameraId: string,
    payload: { version: string; rules: Record<string, unknown>; active?: boolean }
  ) =>
    request<CameraConfig>(`/api/v1/cameras/${encodeURIComponent(cameraId)}/configs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  events: (filters: EventFilters = {}) =>
    request<Page<ComplianceEvent>>(
      `/api/v1/events${buildQuery({
        camera_id: filters.camera_id,
        item: filters.item,
        status: filters.status,
        page: filters.page ?? 1,
        page_size: filters.page_size ?? 50,
      })}`
    ),

  reviewEvent: (eventId: string, payload: { reviewer: string; disposition: string; reason?: string }) =>
    request<ComplianceEvent>(`/api/v1/events/${encodeURIComponent(eventId)}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  evidenceMetadata: (opaqueKey: string) =>
    request<EvidenceMetadata>(`/api/v1/evidence/${encodeURIComponent(opaqueKey)}`),

  counts: (filters: CountFilters = {}) =>
    request<CountSummary[]>(
      `/api/v1/counts/series${buildQuery({
        camera_id: filters.camera_id,
        class: filters.class,
        bucket: filters.bucket,
      })}`
    ),

  downloadCsv: async (kind: "events" | "counts", filters: Record<string, string | undefined>) => {
    const path = `/api/v1/exports/${kind}.csv${buildQuery(filters)}`
    const response = await fetch(`${baseUrl}${path}`, { headers: authHeaders() })
    if (!response.ok) throw new Error(`Export failed (${response.status})`)
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    const link = document.createElement("a")
    link.href = url
    link.download = `${kind}.csv`
    link.click()
    URL.revokeObjectURL(url)
  },

  schedules: () => request<ReportSchedule[]>("/api/v1/report-schedules"),

  createSchedule: (payload: {
    id: string
    owner: string
    recipient_ref: string
    recurrence: string
    timezone: string
    channel?: string
    filters?: Record<string, unknown>
    enabled?: boolean
  }) =>
    request<ReportSchedule>("/api/v1/report-schedules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  patchSchedule: (
    scheduleId: string,
    payload: { enabled?: boolean; recurrence?: string; timezone?: string }
  ) =>
    request<ReportSchedule>(`/api/v1/report-schedules/${encodeURIComponent(scheduleId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  auditLogs: (filters: { actor?: string; action?: string; limit?: number } = {}) =>
    request<AuditLog[]>(`/api/v1/audit${buildQuery(filters)}`),

  users: () => request<UserRecord[]>("/api/v1/auth/users"),

  createUser: (payload: { username: string; password: string; role: string }) =>
    request<UserRecord>("/api/v1/auth/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  serviceTokens: () => request<ServiceTokenRecord[]>("/api/v1/auth/service-tokens"),

  createServiceToken: (payload: { name: string; scope: string }) =>
    request<ServiceTokenRecord>("/api/v1/auth/service-tokens", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeServiceToken: (tokenId: string) =>
    request<ServiceTokenRecord>(`/api/v1/auth/service-tokens/${encodeURIComponent(tokenId)}`, {
      method: "DELETE",
    }),
}
