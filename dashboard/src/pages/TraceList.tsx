import { useState, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search, ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react'
import clsx from 'clsx'
import { useTraces } from '../hooks/useApi'
import { SpanStatus, TraceFilter } from '../types'

// ─── helpers ──────────────────────────────────────────────────────────────────

function fmtDuration(ms: number | null): string {
  if (ms == null) return '—'
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)}s`
  return `${ms}ms`
}

function fmtCost(usd: number): string {
  if (usd === 0) return '$0'
  if (usd < 0.001) return `$${usd.toFixed(5)}`
  return `$${usd.toFixed(4)}`
}

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  return String(n)
}

function fmtTime(iso: string): string {
  return new Date(iso).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// ─── status badge ─────────────────────────────────────────────────────────────

function StatusBadge({ status }: { status: SpanStatus }) {
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium',
        status === SpanStatus.OK && 'bg-emerald-900/40 text-emerald-300 border border-emerald-700/40',
        status === SpanStatus.ERROR && 'bg-red-900/40 text-red-300 border border-red-700/40',
        status === SpanStatus.RUNNING && 'bg-blue-900/40 text-blue-300 border border-blue-700/40',
      )}
    >
      <span
        className={clsx(
          'w-1.5 h-1.5 rounded-full flex-shrink-0',
          status === SpanStatus.OK && 'bg-emerald-400',
          status === SpanStatus.ERROR && 'bg-red-400',
          status === SpanStatus.RUNNING && 'bg-blue-400 animate-pulse',
        )}
      />
      {status.toUpperCase()}
    </span>
  )
}

// ─── filter bar ───────────────────────────────────────────────────────────────

const AGENT_TYPES = ['LangChain', 'CrewAI', 'AutoGen', 'Claude Agent SDK']

interface FilterBarProps {
  filter: TraceFilter
  onChange: (f: Partial<TraceFilter>) => void
  onRefresh: () => void
  loading: boolean
}

function FilterBar({ filter, onChange, onRefresh, loading }: FilterBarProps) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      {/* search */}
      <div className="relative flex-1 min-w-[200px]">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-500" />
        <input
          type="text"
          placeholder="Search traces…"
          value={filter.search ?? ''}
          onChange={e => onChange({ search: e.target.value, page: 1 })}
          className="w-full pl-9 pr-3 py-2 bg-slate-800 border border-slate-700 rounded-lg text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
        />
      </div>

      {/* agent type */}
      <select
        value={filter.agent_type ?? ''}
        onChange={e => onChange({ agent_type: e.target.value || undefined, page: 1 })}
        className="py-2 pl-3 pr-8 bg-slate-800 border border-slate-700 rounded-lg text-sm text-slate-200 focus:outline-none focus:border-blue-500 transition-colors appearance-none cursor-pointer"
      >
        <option value="">All Agents</option>
        {AGENT_TYPES.map(a => <option key={a} value={a}>{a}</option>)}
      </select>

      {/* status */}
      <select
        value={filter.status ?? ''}
        onChange={e => onChange({ status: (e.target.value as SpanStatus) || undefined, page: 1 })}
        className="py-2 pl-3 pr-8 bg-slate-800 border border-slate-700 rounded-lg text-sm text-slate-200 focus:outline-none focus:border-blue-500 transition-colors appearance-none cursor-pointer"
      >
        <option value="">All Statuses</option>
        <option value={SpanStatus.OK}>OK</option>
        <option value={SpanStatus.ERROR}>Error</option>
        <option value={SpanStatus.RUNNING}>Running</option>
      </select>

      {/* refresh */}
      <button
        onClick={onRefresh}
        disabled={loading}
        className="p-2 bg-slate-800 border border-slate-700 rounded-lg text-slate-400 hover:text-slate-200 hover:border-slate-600 transition-colors disabled:opacity-50"
      >
        <RefreshCw className={clsx('w-4 h-4', loading && 'animate-spin')} />
      </button>
    </div>
  )
}

// ─── page ─────────────────────────────────────────────────────────────────────

export default function TraceList() {
  const navigate = useNavigate()
  const [filter, setFilter] = useState<TraceFilter>({ page: 1, page_size: 15 })

  const { response, loading, refetch } = useTraces(filter)

  const updateFilter = useCallback((updates: Partial<TraceFilter>) => {
    setFilter(prev => ({ ...prev, ...updates }))
  }, [])

  const traces = response?.traces ?? []
  const total = response?.total ?? 0
  const totalPages = response?.total_pages ?? 1
  const page = filter.page ?? 1

  return (
    <div className="p-6 space-y-5 max-w-7xl mx-auto">
      {/* header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Traces</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            {loading ? 'Loading…' : `${total.toLocaleString()} trace${total !== 1 ? 's' : ''}`}
          </p>
        </div>
      </div>

      {/* filter bar */}
      <FilterBar filter={filter} onChange={updateFilter} onRefresh={refetch} loading={loading} />

      {/* table */}
      <div className="bg-slate-800 border border-slate-700 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-700">
                {['ID', 'Name', 'Agent', 'Status', 'Duration', 'Tokens', 'Cost', 'Time'].map(h => (
                  <th key={h} className="px-4 py-3 text-left text-xs text-slate-500 font-medium uppercase tracking-wider whitespace-nowrap">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading && traces.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-slate-500">
                    <div className="flex flex-col items-center gap-2">
                      <div className="w-6 h-6 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
                      <span className="text-sm">Loading traces…</span>
                    </div>
                  </td>
                </tr>
              ) : traces.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-slate-500 text-sm">
                    No traces found matching your filters.
                  </td>
                </tr>
              ) : (
                traces.map(t => (
                  <tr
                    key={t.trace_id}
                    onClick={() => navigate(`/traces/${t.trace_id}`)}
                    className="border-b border-slate-700/30 hover:bg-slate-700/30 cursor-pointer transition-colors group"
                  >
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-slate-500 group-hover:text-slate-400 transition-colors">
                        {t.trace_id.slice(0, 12)}…
                      </span>
                    </td>
                    <td className="px-4 py-3 max-w-[220px]">
                      <span className="text-slate-200 font-medium truncate block">{t.name}</span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="text-xs text-slate-400">{t.agent_type}</span>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={t.status} />
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-300">
                      {fmtDuration(t.duration_ms)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-300">
                      {fmtTokens(t.total_tokens)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-300">
                      {fmtCost(t.total_cost_usd)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-xs text-slate-500">
                      {fmtTime(t.start_time)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-slate-700/50">
            <span className="text-xs text-slate-500">
              Page {page} of {totalPages}
            </span>
            <div className="flex items-center gap-1">
              <button
                onClick={() => updateFilter({ page: page - 1 })}
                disabled={page <= 1 || loading}
                className="p-1.5 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              {Array.from({ length: Math.min(totalPages, 5) }, (_, i) => {
                const p = i + 1
                return (
                  <button
                    key={p}
                    onClick={() => updateFilter({ page: p })}
                    className={clsx(
                      'w-7 h-7 rounded text-xs font-medium transition-colors',
                      page === p
                        ? 'bg-blue-600 text-white'
                        : 'text-slate-400 hover:text-slate-200 hover:bg-slate-700',
                    )}
                  >
                    {p}
                  </button>
                )
              })}
              <button
                onClick={() => updateFilter({ page: page + 1 })}
                disabled={page >= totalPages || loading}
                className="p-1.5 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
