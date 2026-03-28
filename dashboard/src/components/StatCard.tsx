import { LucideIcon, TrendingUp, TrendingDown, Minus } from 'lucide-react'
import clsx from 'clsx'

interface StatCardProps {
  label: string
  value: string | number
  icon: LucideIcon
  iconColor?: string
  trend?: number   // percentage, positive = up, negative = down
  trendLabel?: string
  className?: string
}

export default function StatCard({
  label,
  value,
  icon: Icon,
  iconColor = 'text-blue-400',
  trend,
  trendLabel,
  className,
}: StatCardProps) {
  const trendUp = trend !== undefined && trend > 0
  const trendDown = trend !== undefined && trend < 0
  const trendNeutral = trend !== undefined && trend === 0

  return (
    <div className={clsx('bg-slate-800 border border-slate-700 rounded-xl p-5', className)}>
      <div className="flex items-start justify-between">
        <div className="flex-1 min-w-0">
          <p className="text-xs font-medium text-slate-400 uppercase tracking-wider">{label}</p>
          <p className="mt-1.5 text-2xl font-semibold text-slate-100 truncate">{value}</p>
        </div>
        <div className={clsx('w-10 h-10 rounded-lg bg-slate-700/60 flex items-center justify-center flex-shrink-0 ml-3', )}>
          <Icon className={clsx('w-5 h-5', iconColor)} />
        </div>
      </div>

      {trend !== undefined && (
        <div className="mt-3 flex items-center gap-1.5">
          {trendUp && <TrendingUp className="w-3.5 h-3.5 text-emerald-400" />}
          {trendDown && <TrendingDown className="w-3.5 h-3.5 text-red-400" />}
          {trendNeutral && <Minus className="w-3.5 h-3.5 text-slate-500" />}
          <span
            className={clsx(
              'text-xs font-medium',
              trendUp && 'text-emerald-400',
              trendDown && 'text-red-400',
              trendNeutral && 'text-slate-500',
            )}
          >
            {trendUp ? '+' : ''}{trend.toFixed(1)}%
          </span>
          {trendLabel && (
            <span className="text-xs text-slate-500">{trendLabel}</span>
          )}
        </div>
      )}
    </div>
  )
}
