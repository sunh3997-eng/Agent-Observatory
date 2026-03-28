export enum SpanKind {
  LLM = 'llm',
  TOOL = 'tool',
  CHAIN = 'chain',
  AGENT = 'agent',
  RETRIEVER = 'retriever',
  EMBEDDING = 'embedding',
  CUSTOM = 'custom',
}

export enum SpanStatus {
  OK = 'ok',
  ERROR = 'error',
  RUNNING = 'running',
}

export interface TokenUsage {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface Span {
  span_id: string
  trace_id: string
  parent_span_id: string | null
  name: string
  kind: SpanKind
  status: SpanStatus
  start_time: string   // ISO 8601
  end_time: string | null
  duration_ms: number | null
  inputs: Record<string, unknown> | null
  outputs: Record<string, unknown> | null
  attributes: Record<string, unknown>
  token_usage: TokenUsage | null
  model: string | null
  cost_usd: number | null
  error: string | null
  children?: Span[]
}

export interface Trace {
  trace_id: string
  name: string
  agent_type: string
  status: SpanStatus
  start_time: string
  end_time: string | null
  duration_ms: number | null
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
  total_cost_usd: number
  span_count: number
  error: string | null
  spans: Span[]
  root_span: Span | null
}

export interface Stats {
  total_traces: number
  traces_last_24h: number
  avg_duration_ms: number
  total_cost_usd: number
  total_cost_last_24h: number
  error_rate: number
  total_tokens: number
  tokens_last_24h: number
  top_models: { model: string; count: number; cost_usd: number }[]
  agent_type_breakdown: { agent_type: string; count: number }[]
  hourly_stats: HourlyStat[]
}

export interface HourlyStat {
  hour: string
  trace_count: number
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
  total_cost_usd: number
  error_count: number
}

export interface TracesListResponse {
  traces: Trace[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface TraceFilter {
  agent_type?: string
  status?: SpanStatus | ''
  search?: string
  page?: number
  page_size?: number
}
