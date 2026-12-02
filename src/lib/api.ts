// API types + fetch helpers for the Sollicitaties2026 dashboard.
// Mirrors the FastAPI contract in api.py.

export type Tier = "strong" | "consider" | "low"

export interface Profile {
  name: string
  location: string
  email?: string
  phone?: string
  target_titles: string[]
  core_skills: string[]
  languages: string[]
  about?: string
  has_profile?: boolean
}

export interface Listing {
  title: string
  company: string
  location?: string
  remote?: string
  source_site?: string
  apply_url?: string
  score: number
  tier: Tier
  flags?: string[]
  skills?: string[]
  languages?: string[]
  description_summary?: string
  posted_date?: string
  experience_level?: string
  is_new?: boolean
}

export interface Application extends Listing {
  job_id: string
  applied_date: string
  cover_letter?: string
  cv?: string
}

export interface Scan {
  name: string
  stem: string
}

export interface ScheduleInfo {
  next_run: string | null
  days: string[]
  hour: number
}

export interface ScanResult {
  file: string | null
  listings: Listing[]
}

function fromStore(key: string): string {
  if (typeof window !== "undefined" && window.localStorage) {
    return window.localStorage.getItem(key) ?? ""
  }
  return ""
}

// Backend location. The PC backend is reached through a Cloudflare quick tunnel
// whose URL changes whenever it restarts (e.g. after a PC reboot). The watchdog
// publishes the current URL to this public gist, so the app always discovers the
// live backend automatically — no manual setup, ever. A fixed (non-tunnel) address
// set in the in-app "Backend instellen" form or the build-time env wins; tunnel
// addresses there are ignored, since only the gist knows the live one.
const BACKEND_URL_SOURCE =
  "https://gist.githubusercontent.com/moniabentahar/7684501d6354213b227c6bcbd84ea19d/raw/backend.txt"
const DEFAULT_BACKEND = "https://talking-gen-districts-evidence.trycloudflare.com"

let _basePromise: Promise<string> | null = null

// Quick-tunnel addresses (trycloudflare.com) die whenever the tunnel restarts,
// so one saved by hand must never outrank the live address in the gist.
function isEphemeralTunnel(url: string): boolean {
  return /\.trycloudflare\.com|\.loca\.lt/i.test(url)
}

function clearOverride(): void {
  try {
    window.localStorage.removeItem("apiBaseUrl")
  } catch {
    /* ignore */
  }
}

async function resolveBase(): Promise<string> {
  let override = fromStore("apiBaseUrl")
  // A stale manual override pointing at the old localtunnel host would shadow the
  // auto-discovery forever (localtunnel is retired). Clear + ignore it so the gist wins.
  if (isEphemeralTunnel(override)) {
    clearOverride()
    override = ""
  }
  if (override) return override.replace(/\/+$/, "")
  const envBase = import.meta.env.VITE_API_BASE_URL
  if (envBase && !isEphemeralTunnel(envBase)) return envBase.replace(/\/+$/, "")
  try {
    const res = await fetch(`${BACKEND_URL_SOURCE}?t=${Date.now()}`, { cache: "no-store" })
    if (res.ok) {
      const url = (await res.text()).trim()
      if (url.startsWith("https://")) return url.replace(/\/+$/, "")
    }
  } catch {
    /* network/CORS issue — fall back below */
  }
  return DEFAULT_BACKEND
}

function getBase(): Promise<string> {
  if (!_basePromise) _basePromise = resolveBase()
  return _basePromise
}

// Cloudflare tunnels serve no reminder page, but this header is harmless and keeps
// the app working if the backend is ever reached through another tunnel.
const TUNNEL_HEADERS: Record<string, string> = { "bypass-tunnel-reminder": "1" }

// A dead quick tunnel answers 530/502/503/404 from Cloudflare, or fails outright.
const DEAD_TUNNEL_STATUSES = new Set([404, 502, 503, 530])

/**
 * fetch() against the backend. The tunnel URL changes when the watchdog restarts
 * the tunnel (e.g. after a network hiccup), so an open page would keep calling a
 * dead address. On a network error or dead-tunnel status, re-read the current
 * URL from the gist and retry once.
 */
async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const withHeaders: RequestInit = { ...init, headers: { ...TUNNEL_HEADERS, ...(init.headers ?? {}) } }
  const base = await getBase()
  try {
    const res = await fetch(`${base}${path}`, withHeaders)
    if (!DEAD_TUNNEL_STATUSES.has(res.status)) return res
  } catch {
    /* network error — fall through to rediscovery */
  }
  // The current address is dead: drop any hand-set address and re-read the gist.
  clearOverride()
  _basePromise = null
  const fresh = await getBase()
  return fetch(`${fresh}${path}`, withHeaders)
}

async function getJson<T>(path: string): Promise<T> {
  const res = await apiFetch(path)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} — ${path}`)
  return res.json() as Promise<T>
}

export const api = {
  profile: () => getJson<Profile>("/api/profile"),
  scans: () => getJson<Scan[]>("/api/scans"),
  latest: () => getJson<ScanResult>("/api/scan/latest"),
  scan: (name: string) => getJson<ScanResult>(`/api/scan/${encodeURIComponent(name)}`),
  status: () => getJson<{ running: boolean }>("/api/scan/status"),

  async uploadCv(file: File): Promise<Profile> {
    const form = new FormData()
    form.append("file", file)
    const res = await apiFetch("/api/profile/upload", { method: "POST", body: form, headers: TUNNEL_HEADERS })
    if (!res.ok) {
      let detail = "could not read the CV"
      try {
        detail = ((await res.json()) as { detail?: string }).detail ?? detail
      } catch {
        /* keep default */
      }
      throw new Error(detail)
    }
    return res.json() as Promise<Profile>
  },

  async runScan(): Promise<"started" | "already-running"> {
    const res = await apiFetch("/api/scan/run", { method: "POST", headers: TUNNEL_HEADERS })
    if (res.status === 409) return "already-running"
    if (!res.ok) throw new Error(`Backend antwoordde ${res.status} (${await getBase()})`)
    return "started"
  },

  schedule: () => getJson<ScheduleInfo>("/api/scan/schedule"),

  applications: () => getJson<Application[]>("/api/applications"),

  async saveApplication(job: Listing, letter?: string, cv?: string): Promise<{ ok: boolean; job_id: string }> {
    const body = { ...job, ...(letter ? { cover_letter: letter } : {}), ...(cv ? { cv } : {}) }
    const res = await apiFetch("/api/applications", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify(body),
    })
    if (!res.ok) throw new Error("could not save application")
    return res.json()
  },

  async deleteApplication(jobId: string): Promise<void> {
    const res = await apiFetch(`/api/applications/${jobId}`, { method: "DELETE", headers: TUNNEL_HEADERS })
    if (!res.ok) throw new Error("could not delete application")
  },

  async generateLetter(job: Listing): Promise<string> {
    const res = await apiFetch("/api/generate-letter", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify(job),
    })
    if (!res.ok) throw new Error("could not generate letter")
    const data = (await res.json()) as { letter: string }
    return data.letter
  },

  async generateCv(job: Listing): Promise<string> {
    const res = await apiFetch("/api/generate-cv", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify(job),
    })
    if (!res.ok) throw new Error("could not generate cv")
    const data = (await res.json()) as { cv: string }
    return data.cv
  },

  /** Rewrite the CV following the user's remarks (always English, no invented facts). */
  async reviseCv(job: Listing, cv: string, remarks: string): Promise<string> {
    const res = await apiFetch("/api/revise-cv", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify({ job, cv, remarks }),
    })
    if (!res.ok) {
      const detail = await res.json().catch(() => null)
      throw new Error(detail?.detail ?? "could not revise cv")
    }
    const data = (await res.json()) as { cv: string }
    return data.cv
  },

  async saveAbout(about: string): Promise<void> {
    const res = await apiFetch("/api/profile/about", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify({ about }),
    })
    if (!res.ok) throw new Error("could not save about")
  },

  async uploadAbout(file: File): Promise<string> {
    const form = new FormData()
    form.append("file", file)
    const res = await apiFetch("/api/profile/about/upload", { method: "POST", body: form, headers: TUNNEL_HEADERS })
    if (!res.ok) {
      let detail = "kon het bestand niet lezen"
      try {
        detail = ((await res.json()) as { detail?: string }).detail ?? detail
      } catch {
        /* keep default */
      }
      throw new Error(detail)
    }
    const data = (await res.json()) as { text: string }
    return data.text
  },

  // Fallback for sandboxes that block multipart: send the file content as base64 JSON.
  async uploadAboutBase64(filename: string, data: string): Promise<string> {
    const res = await apiFetch("/api/profile/about/upload-base64", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify({ filename, data }),
    })
    if (!res.ok) throw new Error("kon het bestand niet lezen")
    return ((await res.json()) as { text: string }).text
  },

  async analyzeFit(job: Listing): Promise<FitAdvice> {
    const res = await apiFetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...TUNNEL_HEADERS },
      body: JSON.stringify(job),
    })
    if (!res.ok) throw new Error("could not analyze")
    return res.json() as Promise<FitAdvice>
  },
}

export interface FitAdvice {
  fit: "sterk" | "overweeg" | "zwak" | ""
  analysis: string
  recommendation: string
}

// ── Presentation helpers ──────────────────────────────────────────────

export const TIER_META: Record<Tier, { label: string; color: string }> = {
  strong: { label: "Sterk", color: "var(--tier-strong)" },
  consider: { label: "Overweeg", color: "var(--tier-consider)" },
  low: { label: "Laag", color: "var(--tier-low)" },
}

export function tierColor(tier: string): string {
  return TIER_META[tier as Tier]?.color ?? "var(--tier-low)"
}

export function tierLabel(tier: string): string {
  return TIER_META[tier as Tier]?.label ?? tier
}

/** Stable identity for a listing without recomputing the server-side md5. */
export function listingKey(job: Listing): string {
  return `${job.title}|${job.company}|${job.apply_url ?? ""}`
}

/** Stable identity for matching the same job across re-scans. Ignores apply_url
 * (which can differ per source/scan) so "applied" and "hidden" survive a rescan. */
export function jobMatchKey(job: { title: string; company: string }): string {
  return `${job.title.trim().toLowerCase()}|${job.company.trim().toLowerCase()}`
}

export function postedAgo(dateStr?: string): string | null {
  if (!dateStr || dateStr === "unknown" || dateStr === "") return null
  const d = new Date(dateStr)
  if (Number.isNaN(d.getTime())) return dateStr
  const days = Math.floor((Date.now() - d.getTime()) / 86_400_000)
  if (days === 0) return "vandaag"
  if (days === 1) return "gisteren"
  if (days < 7) return `${days} dagen geleden`
  if (days < 14) return "vorige week"
  if (days < 30) return `${Math.floor(days / 7)} weken geleden`
  if (days < 60) return "vorige maand"
  return `${Math.floor(days / 30)} maanden geleden`
}

export function formatAppliedDate(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString("nl-BE", { day: "numeric", month: "long", year: "numeric" })
}

/** "scan_all_2026-05-30_1508.csv" → "30 mei 2026 om 15:08" */
export function parseScanFileName(filename: string): string {
  const m = filename.match(/(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})/)
  if (!m) return filename
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]))
  return dt.toLocaleString("nl-BE", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" })
}

/** ISO timestamp → "dinsdag 3 juni om 08:00" */
export function formatNextScan(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString("nl-BE", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })
}
