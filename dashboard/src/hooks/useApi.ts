import { useState, useEffect, useCallback } from 'react'
import { Trace, Stats, TracesListResponse, TraceFilter } from '../types'
import { MOCK_TRACES, getMockStats } from '../data/mockData'

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true' || true // default to demo

// ─── helper ──────────────────────────────────────────────────────────────────

async function apiFetch<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) throw new Error(`API error ${res.status}: ${res.statusText}`)
  return res.json() as Promise<T>
}

// ─── useStats ────────────────────────────────────────────────────────────────

interface UseStatsResult {
  stats: Stats | null
  loading: boolean
  error: string | null
  refetch: () => void
}

export function useStats(): UseStatsResult {
  const [stats, setStats] = useState<Stats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const fetch_ = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      if (DEMO_MODE) {
        await delay(300)
        setStats(getMockStats())
      } else {
        const data = await apiFetch<Stats>('/api/stats')
        setStats(data)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetch_() }, [fetch_])

  return { stats, loading, error, refetch: fetch_ }
}

// ─── useTraces ───────────────────────────────────────────────────────────────

interface UseTracesResult {
  response: TracesListResponse | null
  loading: boolean
  error: string | null
  refetch: () => void
}

export function useTraces(filter: TraceFilter = {}): UseTracesResult {
  const [response, setResponse] = useState<TracesListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const filterKey = JSON.stringify(filter)

  const fetch_ = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      if (DEMO_MODE) {
        await delay(200)
        const page = filter.page ?? 1
        const pageSize = filter.page_size ?? 20
        let filtered = [...MOCK_TRACES]

        if (filter.agent_type) {
          filtered = filtered.filter(t => t.agent_type === filter.agent_type)
        }
        if (filter.status) {
          filtered = filtered.filter(t => t.status === filter.status)
        }
        if (filter.search) {
          const q = filter.search.toLowerCase()
          filtered = filtered.filter(t =>
            t.name.toLowerCase().includes(q) || t.trace_id.toLowerCase().includes(q),
          )
        }

        const total = filtered.length
        const start = (page - 1) * pageSize
        const paginated = filtered.slice(start, start + pageSize)

        setResponse({
          traces: paginated,
          total,
          page,
          page_size: pageSize,
          total_pages: Math.ceil(total / pageSize),
        })
      } else {
        const params = new URLSearchParams()
        if (filter.agent_type) params.set('agent_type', filter.agent_type)
        if (filter.status) params.set('status', filter.status)
        if (filter.search) params.set('search', filter.search)
        if (filter.page) params.set('page', String(filter.page))
        if (filter.page_size) params.set('page_size', String(filter.page_size))
        const data = await apiFetch<TracesListResponse>(`/api/traces?${params}`)
        setResponse(data)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      setLoading(false)
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterKey])

  useEffect(() => { fetch_() }, [fetch_])

  return { response, loading, error, refetch: fetch_ }
}

// ─── useTrace ────────────────────────────────────────────────────────────────

interface UseTraceResult {
  trace: Trace | null
  loading: boolean
  error: string | null
}

export function useTrace(id: string | undefined): UseTraceResult {
  const [trace, setTrace] = useState<Trace | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setLoading(true)
    setError(null)
    ;(async () => {
      try {
        if (DEMO_MODE) {
          await delay(150)
          const found = MOCK_TRACES.find(t => t.trace_id === id) ?? null
          if (!cancelled) setTrace(found)
        } else {
          const data = await apiFetch<Trace>(`/api/traces/${id}`)
          if (!cancelled) setTrace(data)
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Unknown error')
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => { cancelled = true }
  }, [id])

  return { trace, loading, error }
}

// ─── utility ─────────────────────────────────────────────────────────────────

function delay(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms))
}
