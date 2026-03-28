import { useState } from 'react'
import { ChevronRight, ChevronDown, Zap, Wrench, Link2, Bot, Database, Hash } from 'lucide-react'
import clsx from 'clsx'
import { Span, SpanKind, SpanStatus } from '../types'

// ─── span kind config ────────────────────────────────────────────────────────

interface KindConfig {
  label: string
  icon: React.ElementType
  bgColor: string
  textColor: string
  barColor: string
  borderColor: string
}

const KIND_CONFIG: Record<SpanKind, KindConfig> = {
  [SpanKind.LLM]: {
    label: 'LLM',
    icon: Zap,
    bgColor: 'bg-purple-900/40',
    textColor: 'text-purple-300',
    barColor: 'bg-purple-500',
    borderColor: 'border-purple-700/50',
  },
  [SpanKind.TOOL]: {
    label: 'Tool',
    icon: Wrench,
    bgColor: 'bg-orange-900/40',
    textColor: 'text-orange-300',
    barColor: 'bg-orange-500',
    borderColor: 'border-orange-700/50',
  },
  [SpanKind.CHAIN]: {
    label: 'Chain',
    icon: Link2,
    bgColor: 'bg-blue-900/40',
    textColor: 'text-blue-300',
    barColor: 'bg-blue-500',
    borderColor: 'border-blue-700/50',
  },
  [SpanKind.AGENT]: {
    label: 'Agent',
    icon: Bot,
    bgColor: 'bg-green-900/40',
    textColor: 'text-green-300',
    barColor: 'bg-green-500',
    borderColor: 'border-green-700/50',
  },
  [SpanKind.RETRIEVER]: {
    label: 'Retriever',
    icon: Database,
    bgColor: 'bg-cyan-900/40',
    textColor: 'text-cyan-300',
    barColor: 'bg-cyan-500',
    borderColor: 'border-cyan-700/50',
  },
  [SpanKind.EMBEDDING]: {
    label: 'Embedding',
    icon: Hash,
    bgColor: 'bg-yellow-900/40',
    textColor: 'text-yellow-300',
    barColor: 'bg-yellow-500',
    borderColor: 'border-yellow-700/50',
  },
  [SpanKind.CUSTOM]: {
    label: 'Custom',
    icon: Hash,
    bgColor: 'bg-slate-700/60',
    textColor: 'text-slate-300',
    barColor: 'bg-slate-500',
    borderColor: 'border-slate-600',
  },
}

// ─── duration bar ────────────────────────────────────────────────────────────

function DurationBar({
  durationMs,
  totalMs,
  barColor,
}: {
  durationMs: number
  totalMs: number
  barColor: string
}) {
  const pct = totalMs > 0 ? Math.max(2, (durationMs / totalMs) * 100) : 2
  return (
    <div className="w-24 h-1.5 bg-slate-700 rounded-full overflow-hidden flex-shrink-0">
      <div
        className={clsx('h-full rounded-full', barColor)}
        style={{ width: `${Math.min(pct, 100)}%` }}
      />
    </div>
  )
}

// ─── single span row ─────────────────────────────────────────────────────────

interface SpanRowProps {
  span: Span
  depth: number
  totalMs: number
  selected: boolean
  onSelect: (span: Span) => void
}

function SpanRow({ span, depth, totalMs, selected, onSelect }: SpanRowProps) {
  const [expanded, setExpanded] = useState(depth === 0)
  const hasChildren = span.children && span.children.length > 0
  const cfg = KIND_CONFIG[span.kind] ?? KIND_CONFIG[SpanKind.CUSTOM]
  const Icon = cfg.icon
  const isError = span.status === SpanStatus.ERROR

  const durationMs = span.duration_ms ?? 0
  const durationLabel =
    durationMs >= 1000
      ? `${(durationMs / 1000).toFixed(2)}s`
      : `${durationMs}ms`

  return (
    <>
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect(span)}
        onKeyDown={e => e.key === 'Enter' && onSelect(span)}
        className={clsx(
          'group flex items-center gap-2 px-3 py-2 rounded-lg cursor-pointer transition-colors text-sm',
          selected
            ? 'bg-blue-600/20 border border-blue-600/30'
            : 'hover:bg-slate-700/50 border border-transparent',
        )}
        style={{ paddingLeft: `${depth * 20 + 12}px` }}
      >
        {/* expand toggle */}
        <button
          onClick={e => { e.stopPropagation(); setExpanded(v => !v) }}
          className={clsx(
            'w-4 h-4 flex-shrink-0 flex items-center justify-center rounded text-slate-500 hover:text-slate-300',
            !hasChildren && 'invisible',
          )}
        >
          {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        </button>

        {/* kind badge */}
        <span
          className={clsx(
            'flex items-center gap-1 px-1.5 py-0.5 rounded text-xs font-medium flex-shrink-0',
            cfg.bgColor,
            cfg.textColor,
          )}
        >
          <Icon className="w-3 h-3" />
          {cfg.label}
        </span>

        {/* name */}
        <span className={clsx('flex-1 truncate font-medium', isError ? 'text-red-300' : 'text-slate-200')}>
          {span.name}
        </span>

        {/* token usage inline for LLM */}
        {span.kind === SpanKind.LLM && span.token_usage && (
          <span className="text-xs text-purple-400 flex-shrink-0 hidden sm:block">
            {span.token_usage.total_tokens.toLocaleString()} tok
          </span>
        )}

        {/* model */}
        {span.model && (
          <span className="text-xs text-slate-500 flex-shrink-0 hidden md:block truncate max-w-[120px]">
            {span.model}
          </span>
        )}

        {/* error indicator */}
        {isError && (
          <span className="flex-shrink-0 w-1.5 h-1.5 rounded-full bg-red-500" />
        )}

        {/* duration bar */}
        <DurationBar durationMs={durationMs} totalMs={totalMs} barColor={cfg.barColor} />

        {/* duration label */}
        <span className="text-xs text-slate-400 flex-shrink-0 w-14 text-right">{durationLabel}</span>
      </div>

      {/* children */}
      {expanded && hasChildren && (
        <div>
          {span.children!.map(child => (
            <SpanRow
              key={child.span_id}
              span={child}
              depth={depth + 1}
              totalMs={totalMs}
              selected={selected && false}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </>
  )
}

// ─── public component ────────────────────────────────────────────────────────

interface SpanTreeProps {
  rootSpan: Span
  totalMs: number
  selectedSpanId?: string | null
  onSelectSpan: (span: Span) => void
}

export default function SpanTree({ rootSpan, totalMs, selectedSpanId, onSelectSpan }: SpanTreeProps) {
  function renderSpan(span: Span, depth: number): React.ReactNode {
    const isSelected = span.span_id === selectedSpanId
    return (
      <div key={span.span_id}>
        <SpanRow
          span={span}
          depth={depth}
          totalMs={totalMs}
          selected={isSelected}
          onSelect={onSelectSpan}
        />
        {span.children?.map(child => renderSpan(child, depth + 1))}
      </div>
    )
  }

  return (
    <div className="space-y-0.5">
      {/* header row */}
      <div className="flex items-center gap-2 px-3 py-1.5 text-xs text-slate-500 border-b border-slate-700/50 mb-1">
        <span className="w-4" />
        <span className="w-14 flex-shrink-0">Kind</span>
        <span className="flex-1">Span Name</span>
        <span className="w-24 flex-shrink-0">Duration</span>
        <span className="w-14 text-right flex-shrink-0">Time</span>
      </div>
      {renderSpan(rootSpan, 0)}
    </div>
  )
}
