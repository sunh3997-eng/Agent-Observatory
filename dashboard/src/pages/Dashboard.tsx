import { useNavigate } from 'react-router-dom'
import { Activity, DollarSign, Clock, AlertTriangle } from 'lucide-react'
import {
  PieChart,
  Pie,
  Cell,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from 'recharts'
import clsx from 'clsx'
import { useStats, useTraces } from '../hooks/useApi'
import StatCard from '../components/StatCard'
import TokenChart from '../components/TokenChart'
import CostChart from '../components/CostChart'
import { SpanStatus, Trace } from '../types'

// ─── helpers ──────────────────────────────────────────────────────────────────

function fmtDuration(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${ms}ms`
}

function fmtCost(usd: number): string {
  if (usd < 0.01) return `$${usd.toFixed(5)}`
  return `$${usd.toFixed(4)}`
}

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  return String(n)
}

// ─── status badge ─────────────────────────────────────────────────────────────

function StatusBadge({ status }: { status: SpanStatus }) {
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium',
        status === SpanStatus.OK && 'bg-emerald-900/50 text-emerald-300',
        status === SpanStatus.ERROR && 'bg-red-900/50 text-red-300',
        status === SpanStatus.RUNNING && 'bg-blue-900/50 text-blue-300',
      )}
    >
      <span
        className={clsx(
          'w-1.5 h-1.5 rounded-full',
          status === SpanStatus.OK && 'bg-emerald-400',
          status === SpanStatus.ERROR && 'bg-red-400',
          status === SpanStatus.RUNNING && 'bg-blue-400 animate-pulse',
        )}
      />
      {status}
    </span>
  )
}

// ─── model pie ────────────────────────────────────────────────────────────────

const PIE_COLORS = ['#3b82f6', '#8b5cf6', '#10b981', '#f59e0b', '#ef4444']

function ModelPie({ models }: { models: { model: string; count: number; cost_usd: number }[] }) {
  const data = models.map(m => ({ name: m.model, value: m.count }))
  return (
    <div className="bg-slate-800 border border-slate-700 rounded-xl p-5">
      <h3 className="text-sm font-semibold text-slate-200 mb-4">Model Distribution</h3>
      <ResponsiveContainer width="100%" height={220}>
        <PieChart>
          <Pie
            data={data}
            cx="50%"
            cy="50%"
            innerRadius={55}
            outerRadius={85}
            paddingAngle={3}
            dataKey="value"
          >
            {data.map((_, i) => (
              <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
            ))}
          </Pie>
          <Tooltip
            contentStyle={{
              background: '#1e293b',
              border: '1px solid #334155',
              borderRadius: '8px',
              fontSize: 12,
              color: '#f1f5f9',
            }}
          />
          <Legend
            wrapperStyle={{ fontSize: 11, color: '#94a3b8' }}
            formatter={(value: string) =>
              value.length > 22 ? value.slice(0, 22) + '…' : value
            }
          />
        </PieChart>
      </ResponsiveContainer>
    </div>
  )
}

// ─── recent traces table ──────────────────────────────────────────────────────

function RecentTraces({ traces }: { traces: Trace[] }) {
  const navigate = useNavigate()
  return (
    <div className="bg-slate-800 border border-slate-700 rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-slate-700">
        <h3 className="text-sm font-semibold text-slate-200">Recent Traces</h3>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-700/50">
              {['Name', 'Agent', 'Status', 'Duration', 'Tokens', 'Cost'].map(h => (
                <th key={h} className="px-4 py-2.5 text-left text-xs text-slate-500 font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {traces.slice(0, 5).map(t => (
              <tr
                key={t.trace_id}
                onClick={() => navigate(`/traces/${t.trace_id}`)}
                className="border-b border-slate-700/30 hover:bg-slate-700/30 cursor-pointer transition-colors"
              >
                <td className="px-4 py-3">
                  <p className="text-slate-200 font-medium truncate max-w-[200px]">{t.name}</p>
                  <p className="text-slate-500 text-xs font-mono">{t.trace_id.slice(0, 16)}…</p>
                </td>
                <td className="px-4 py-3">
                  <span className="text-slate-300 text-xs">{t.agent_type}</span>
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={t.status} />
                </td>
                <td className="px-4 py-3 text-slate-300">
                  {t.duration_ms != null ? fmtDuration(t.duration_ms) : '—'}
                </td>
                <td className="px-4 py-3 text-slate-300">
                  {fmtTokens(t.total_tokens)}
                </td>
                <td className="px-4 py-3 text-slate-300">
                  {fmtCost(t.total_cost_usd)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ─── page ─────────────────────────────────────────────────────────────────────

export default function Dashboard() {
  const { stats, loading: statsLoading } = useStats()
  const { response } = useTraces({ page_size: 5 })

  if (statsLoading) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
          <p className="text-sm text-slate-400">Loading dashboard…</p>
        </div>
      </div>
    )
  }

  if (!stats) return null

  const totalCostStr = stats.total_cost_usd < 0.01
    ? `$${stats.total_cost_usd.toFixed(4)}`
    : `$${stats.total_cost_usd.toFixed(3)}`

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      {/* page header */}
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Dashboard</h1>
        <p className="text-sm text-slate-400 mt-0.5">Overview of your AI agent activity</p>
      </div>

      {/* stat cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Total Traces"
          value={stats.total_traces.toLocaleString()}
          icon={Activity}
          iconColor="text-blue-400"
          trend={12.4}
          trendLabel="vs last week"
        />
        <StatCard
          label="Avg Duration"
          value={fmtDuration(stats.avg_duration_ms)}
          icon={Clock}
          iconColor="text-yellow-400"
          trend={-8.2}
          trendLabel="vs last week"
        />
        <StatCard
          label="Total Cost"
          value={totalCostStr}
          icon={DollarSign}
          iconColor="text-emerald-400"
          trend={5.7}
          trendLabel="vs last week"
        />
        <StatCard
          label="Error Rate"
          value={`${(stats.error_rate * 100).toFixed(1)}%`}
          icon={AlertTriangle}
          iconColor="text-red-400"
          trend={-3.1}
          trendLabel="vs last week"
        />
      </div>

      {/* charts row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <TokenChart data={stats.hourly_stats} />
        <CostChart data={stats.hourly_stats} />
      </div>

      {/* bottom row: recent traces + model breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2">
          {response && <RecentTraces traces={response.traces} />}
        </div>
        <ModelPie models={stats.top_models} />
      </div>
    </div>
  )
}
