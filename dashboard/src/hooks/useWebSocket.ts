import { useState, useEffect, useRef, useCallback } from 'react'
import { Trace, SpanStatus } from '../types'
import { MOCK_TRACES } from '../data/mockData'

export type WsStatus = 'connecting' | 'connected' | 'disconnected' | 'error'

interface UseWebSocketResult {
  traces: Trace[]
  status: WsStatus
  paused: boolean
  pause: () => void
  resume: () => void
  clear: () => void
}

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true' || true

const DEMO_NAMES = [
  'Summarize customer feedback batch',
  'Generate weekly report',
  'Classify support tickets',
  'Extract entities from contracts',
  'Answer RAG query: product pricing',
  'Multi-agent code review',
  'Translate documents to Spanish',
  'Sentiment analysis pipeline',
]
const AGENT_TYPES = ['LangChain', 'CrewAI', 'AutoGen', 'Claude Agent SDK']
const STATUSES = [SpanStatus.OK, SpanStatus.OK, SpanStatus.OK, SpanStatus.ERROR] // 75% OK

function randomItem<T>(arr: T[]): T {
  return arr[Math.floor(Math.random() * arr.length)]
}

function makeLiveTrace(): Trace {
  const base = randomItem(MOCK_TRACES)
  const newId = `live-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`
  const status = randomItem(STATUSES)
  return {
    ...base,
    trace_id: newId,
    name: randomItem(DEMO_NAMES),
    agent_type: randomItem(AGENT_TYPES),
    status,
    start_time: new Date().toISOString(),
    end_time: new Date().toISOString(),
    error: status === SpanStatus.ERROR ? 'Execution error in agent pipeline' : null,
  }
}

export function useWebSocket(): UseWebSocketResult {
  const [traces, setTraces] = useState<Trace[]>([])
  const [status, setStatus] = useState<WsStatus>('disconnected')
  const [paused, setPaused] = useState(false)
  const pausedRef = useRef(false)
  const wsRef = useRef<WebSocket | null>(null)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const addTrace = useCallback((trace: Trace) => {
    if (pausedRef.current) return
    setTraces(prev => [trace, ...prev].slice(0, 50))
  }, [])

  const pause = useCallback(() => {
    setPaused(true)
    pausedRef.current = true
  }, [])

  const resume = useCallback(() => {
    setPaused(false)
    pausedRef.current = false
  }, [])

  const clear = useCallback(() => {
    setTraces([])
  }, [])

  useEffect(() => {
    if (DEMO_MODE) {
      // simulate WebSocket with interval in demo mode
      setStatus('connecting')
      const connectTimer = setTimeout(() => {
        setStatus('connected')
        intervalRef.current = setInterval(() => {
          addTrace(makeLiveTrace())
        }, 2_500 + Math.random() * 2_500) // every 2.5–5 s
      }, 800)

      return () => {
        clearTimeout(connectTimer)
        if (intervalRef.current) clearInterval(intervalRef.current)
        setStatus('disconnected')
      }
    }

    // real WebSocket
    let reconnectTimer: ReturnType<typeof setTimeout>
    let attempt = 0

    function connect() {
      setStatus('connecting')
      const ws = new WebSocket(`ws://${window.location.host}/ws/live`)
      wsRef.current = ws

      ws.onopen = () => {
        setStatus('connected')
        attempt = 0
      }

      ws.onmessage = (ev) => {
        try {
          const trace = JSON.parse(ev.data) as Trace
          addTrace(trace)
        } catch {
          // ignore malformed messages
        }
      }

      ws.onerror = () => {
        setStatus('error')
      }

      ws.onclose = () => {
        setStatus('disconnected')
        const backoff = Math.min(1000 * 2 ** attempt, 30_000)
        attempt++
        reconnectTimer = setTimeout(connect, backoff)
      }
    }

    connect()

    return () => {
      clearTimeout(reconnectTimer)
      wsRef.current?.close()
    }
  }, [addTrace])

  return { traces, status, paused, pause, resume, clear }
}
