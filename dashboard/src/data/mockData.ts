import { SpanKind, SpanStatus, Span, Trace, Stats, HourlyStat } from '../types'

// ─── helpers ────────────────────────────────────────────────────────────────

function isoOffset(minutesAgo: number): string {
  return new Date(Date.now() - minutesAgo * 60_000).toISOString()
}

function makeSpanId(): string {
  return Math.random().toString(16).slice(2, 18)
}

// ─── span factories ──────────────────────────────────────────────────────────

function makeLLMSpan(
  traceId: string,
  parentId: string | null,
  opts: {
    name: string
    model: string
    prompt: number
    completion: number
    costPer1k: number
    durationMs: number
    startIso: string
    status?: SpanStatus
    error?: string
  },
): Span {
  const endTime = new Date(new Date(opts.startIso).getTime() + opts.durationMs).toISOString()
  const totalTokens = opts.prompt + opts.completion
  const cost = (totalTokens / 1000) * opts.costPer1k
  return {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: parentId,
    name: opts.name,
    kind: SpanKind.LLM,
    status: opts.status ?? SpanStatus.OK,
    start_time: opts.startIso,
    end_time: endTime,
    duration_ms: opts.durationMs,
    inputs: { messages: [{ role: 'user', content: 'Analyze the provided data and summarize key findings.' }] },
    outputs: { content: 'Based on the analysis, the key findings are: 1) Revenue increased 23% YoY, 2) Customer churn decreased to 4.2%.' },
    attributes: { 'llm.model': opts.model, 'llm.provider': opts.model.startsWith('claude') ? 'anthropic' : 'openai' },
    token_usage: { prompt_tokens: opts.prompt, completion_tokens: opts.completion, total_tokens: totalTokens },
    model: opts.model,
    cost_usd: cost,
    error: opts.error ?? null,
    children: [],
  }
}

function makeToolSpan(
  traceId: string,
  parentId: string | null,
  opts: { name: string; tool: string; durationMs: number; startIso: string; status?: SpanStatus },
): Span {
  const endTime = new Date(new Date(opts.startIso).getTime() + opts.durationMs).toISOString()
  return {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: parentId,
    name: opts.name,
    kind: SpanKind.TOOL,
    status: opts.status ?? SpanStatus.OK,
    start_time: opts.startIso,
    end_time: endTime,
    duration_ms: opts.durationMs,
    inputs: { tool_name: opts.tool, args: { query: 'latest quarterly revenue figures' } },
    outputs: { result: 'Q3 2025: $4.2M revenue, 1,240 customers, NPS 67' },
    attributes: { 'tool.name': opts.tool },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: opts.status === SpanStatus.ERROR ? 'Tool execution failed: connection timeout' : null,
    children: [],
  }
}

function makeChainSpan(
  traceId: string,
  parentId: string | null,
  opts: { name: string; durationMs: number; startIso: string; status?: SpanStatus },
  children: Span[],
): Span {
  const endTime = new Date(new Date(opts.startIso).getTime() + opts.durationMs).toISOString()
  return {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: parentId,
    name: opts.name,
    kind: SpanKind.CHAIN,
    status: opts.status ?? SpanStatus.OK,
    start_time: opts.startIso,
    end_time: endTime,
    duration_ms: opts.durationMs,
    inputs: { chain_input: 'Process the user query through the full pipeline' },
    outputs: { chain_output: 'Pipeline completed successfully' },
    attributes: { 'chain.type': 'sequential' },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: null,
    children,
  }
}

// ─── individual trace builders ───────────────────────────────────────────────

function buildLangChainTrace(id: string, minutesAgo: number, status: SpanStatus = SpanStatus.OK): Trace {
  const traceId = id
  const start = isoOffset(minutesAgo)
  const t0 = new Date(start).getTime()

  const retrieverSpan: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null, // will be set
    name: 'VectorStoreRetriever',
    kind: SpanKind.RETRIEVER,
    status: SpanStatus.OK,
    start_time: new Date(t0 + 50).toISOString(),
    end_time: new Date(t0 + 350).toISOString(),
    duration_ms: 300,
    inputs: { query: 'quarterly revenue Q3 2025' },
    outputs: { documents: ['doc_001', 'doc_002', 'doc_003'] },
    attributes: { 'retriever.k': 3 },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: null,
    children: [],
  }

  const llm1 = makeLLMSpan(traceId, null, {
    name: 'ChatOpenAI',
    model: 'gpt-4o',
    prompt: 1_240,
    completion: 380,
    costPer1k: 0.005,
    durationMs: 2_100,
    startIso: new Date(t0 + 400).toISOString(),
    status,
    error: status === SpanStatus.ERROR ? 'Rate limit exceeded' : undefined,
  })

  const chain = makeChainSpan(
    traceId,
    null,
    { name: 'RetrievalQAChain', durationMs: 3_100, startIso: start },
    [retrieverSpan, llm1],
  )

  retrieverSpan.parent_span_id = chain.span_id
  llm1.parent_span_id = chain.span_id

  const totalTokens = 1_240 + 380
  const totalCost = (totalTokens / 1000) * 0.005

  return {
    trace_id: traceId,
    name: 'RetrievalQA: quarterly revenue analysis',
    agent_type: 'LangChain',
    status,
    start_time: start,
    end_time: new Date(t0 + 3_100).toISOString(),
    duration_ms: 3_100,
    total_tokens: totalTokens,
    prompt_tokens: 1_240,
    completion_tokens: 380,
    total_cost_usd: totalCost,
    span_count: 3,
    error: status === SpanStatus.ERROR ? 'Rate limit exceeded' : null,
    spans: [chain, retrieverSpan, llm1],
    root_span: chain,
  }
}

function buildCrewAITrace(id: string, minutesAgo: number, status: SpanStatus = SpanStatus.OK): Trace {
  const traceId = id
  const start = isoOffset(minutesAgo)
  const t0 = new Date(start).getTime()

  const tool1 = makeToolSpan(traceId, null, { name: 'SearchTool', tool: 'web_search', durationMs: 800, startIso: new Date(t0 + 100).toISOString() })
  const tool2 = makeToolSpan(traceId, null, { name: 'CalculatorTool', tool: 'calculator', durationMs: 50, startIso: new Date(t0 + 950).toISOString() })
  const tool3 = makeToolSpan(traceId, null, { name: 'FileWriteTool', tool: 'file_writer', durationMs: 120, startIso: new Date(t0 + 4_200).toISOString(), status: status === SpanStatus.ERROR ? SpanStatus.ERROR : SpanStatus.OK })

  const llm1 = makeLLMSpan(traceId, null, {
    name: 'ResearcherAgent LLM',
    model: 'gpt-4o',
    prompt: 2_100,
    completion: 650,
    costPer1k: 0.005,
    durationMs: 3_200,
    startIso: new Date(t0 + 1_050).toISOString(),
  })

  const llm2 = makeLLMSpan(traceId, null, {
    name: 'WriterAgent LLM',
    model: 'gpt-4o-mini',
    prompt: 3_400,
    completion: 1_200,
    costPer1k: 0.00015,
    durationMs: 2_800,
    startIso: new Date(t0 + 4_350).toISOString(),
  })

  const researchAgent: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'ResearcherAgent',
    kind: SpanKind.AGENT,
    status: SpanStatus.OK,
    start_time: new Date(t0 + 50).toISOString(),
    end_time: new Date(t0 + 4_300).toISOString(),
    duration_ms: 4_250,
    inputs: { task: 'Research current AI market trends and key players' },
    outputs: { result: 'Completed research on AI market trends' },
    attributes: { 'agent.name': 'Researcher', 'agent.role': 'Research Specialist' },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: null,
    children: [tool1, tool2, llm1],
  }

  const writerAgent: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'WriterAgent',
    kind: SpanKind.AGENT,
    status: status,
    start_time: new Date(t0 + 4_300).toISOString(),
    end_time: new Date(t0 + 7_350).toISOString(),
    duration_ms: 3_050,
    inputs: { task: 'Write a comprehensive report based on research findings' },
    outputs: status === SpanStatus.ERROR ? null : { result: 'Report written and saved to disk' },
    attributes: { 'agent.name': 'Writer', 'agent.role': 'Content Writer' },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: status === SpanStatus.ERROR ? 'File write permission denied' : null,
    children: [llm2, tool3],
  }

  tool1.parent_span_id = researchAgent.span_id
  tool2.parent_span_id = researchAgent.span_id
  llm1.parent_span_id = researchAgent.span_id
  llm2.parent_span_id = writerAgent.span_id
  tool3.parent_span_id = writerAgent.span_id

  const rootSpan: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'CrewAI Crew',
    kind: SpanKind.CHAIN,
    status,
    start_time: start,
    end_time: new Date(t0 + 7_400).toISOString(),
    duration_ms: 7_400,
    inputs: { crew_input: 'Produce an AI market analysis report' },
    outputs: status === SpanStatus.ERROR ? null : { crew_output: 'Report successfully generated' },
    attributes: { 'crewai.agents': 2, 'crewai.tasks': 2 },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: status === SpanStatus.ERROR ? 'File write permission denied' : null,
    children: [researchAgent, writerAgent],
  }

  researchAgent.parent_span_id = rootSpan.span_id
  writerAgent.parent_span_id = rootSpan.span_id

  const p1 = 2_100 + 3_400
  const c1 = 650 + 1_200
  const total = p1 + c1
  const cost = (2_100 + 650) / 1000 * 0.005 + (3_400 + 1_200) / 1000 * 0.00015

  return {
    trace_id: traceId,
    name: 'AI Market Analysis Report',
    agent_type: 'CrewAI',
    status,
    start_time: start,
    end_time: new Date(t0 + 7_400).toISOString(),
    duration_ms: 7_400,
    total_tokens: total,
    prompt_tokens: p1,
    completion_tokens: c1,
    total_cost_usd: cost,
    span_count: 7,
    error: status === SpanStatus.ERROR ? 'File write permission denied' : null,
    spans: [rootSpan, researchAgent, writerAgent, tool1, tool2, llm1, llm2, tool3],
    root_span: rootSpan,
  }
}

function buildAutoGenTrace(id: string, minutesAgo: number, status: SpanStatus = SpanStatus.OK): Trace {
  const traceId = id
  const start = isoOffset(minutesAgo)
  const t0 = new Date(start).getTime()

  const llm1 = makeLLMSpan(traceId, null, {
    name: 'AssistantAgent → UserProxy',
    model: 'gpt-4o',
    prompt: 890,
    completion: 210,
    costPer1k: 0.005,
    durationMs: 1_800,
    startIso: new Date(t0 + 200).toISOString(),
  })

  const codeExec: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'CodeExecutor',
    kind: SpanKind.TOOL,
    status: SpanStatus.OK,
    start_time: new Date(t0 + 2_100).toISOString(),
    end_time: new Date(t0 + 3_800).toISOString(),
    duration_ms: 1_700,
    inputs: { code: 'import pandas as pd\ndf = pd.read_csv("data.csv")\nprint(df.describe())' },
    outputs: { stdout: 'count    1000\nmean     42.5\nstd      12.3\n...' },
    attributes: { 'autogen.executor': 'docker', 'autogen.language': 'python' },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: null,
    children: [],
  }

  const llm2 = makeLLMSpan(traceId, null, {
    name: 'AssistantAgent → UserProxy (round 2)',
    model: 'gpt-4o',
    prompt: 1_450,
    completion: 490,
    costPer1k: 0.005,
    durationMs: 2_400,
    startIso: new Date(t0 + 3_900).toISOString(),
    status,
    error: status === SpanStatus.ERROR ? 'Model overloaded' : undefined,
  })

  const rootSpan: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'AutoGen Conversation',
    kind: SpanKind.AGENT,
    status,
    start_time: start,
    end_time: new Date(t0 + 6_400).toISOString(),
    duration_ms: 6_400,
    inputs: { task: 'Analyze the CSV dataset and provide statistical summary with insights' },
    outputs: status === SpanStatus.ERROR ? null : { summary: 'Dataset contains 1000 rows with mean value 42.5. Key insight: significant positive correlation between variables A and B.' },
    attributes: { 'autogen.agents': ['AssistantAgent', 'UserProxyAgent'], 'autogen.max_turns': 10 },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: status === SpanStatus.ERROR ? 'Model overloaded' : null,
    children: [llm1, codeExec, llm2],
  }

  llm1.parent_span_id = rootSpan.span_id
  codeExec.parent_span_id = rootSpan.span_id
  llm2.parent_span_id = rootSpan.span_id

  const p = 890 + 1_450
  const c = 210 + 490
  const total = p + c
  const cost = (total / 1000) * 0.005

  return {
    trace_id: traceId,
    name: 'Dataset Analysis with Code Execution',
    agent_type: 'AutoGen',
    status,
    start_time: start,
    end_time: new Date(t0 + 6_400).toISOString(),
    duration_ms: 6_400,
    total_tokens: total,
    prompt_tokens: p,
    completion_tokens: c,
    total_cost_usd: cost,
    span_count: 4,
    error: status === SpanStatus.ERROR ? 'Model overloaded' : null,
    spans: [rootSpan, llm1, codeExec, llm2],
    root_span: rootSpan,
  }
}

function buildClaudeTrace(id: string, minutesAgo: number): Trace {
  const traceId = id
  const start = isoOffset(minutesAgo)
  const t0 = new Date(start).getTime()

  const tool1 = makeToolSpan(traceId, null, { name: 'Bash', tool: 'bash', durationMs: 450, startIso: new Date(t0 + 300).toISOString() })
  const tool2 = makeToolSpan(traceId, null, { name: 'ReadFile', tool: 'read_file', durationMs: 80, startIso: new Date(t0 + 800).toISOString() })

  const llm1 = makeLLMSpan(traceId, null, {
    name: 'claude-3-5-sonnet',
    model: 'claude-3-5-sonnet-20241022',
    prompt: 3_200,
    completion: 820,
    costPer1k: 0.003,
    durationMs: 4_100,
    startIso: new Date(t0 + 100).toISOString(),
  })

  const llm2 = makeLLMSpan(traceId, null, {
    name: 'claude-3-5-sonnet (follow-up)',
    model: 'claude-3-5-sonnet-20241022',
    prompt: 4_100,
    completion: 1_050,
    costPer1k: 0.003,
    durationMs: 5_200,
    startIso: new Date(t0 + 5_200).toISOString(),
  })

  tool1.parent_span_id = llm1.span_id
  tool2.parent_span_id = llm1.span_id
  llm1.children = [tool1, tool2]

  const rootSpan: Span = {
    span_id: makeSpanId(),
    trace_id: traceId,
    parent_span_id: null,
    name: 'Claude Code Agent Session',
    kind: SpanKind.AGENT,
    status: SpanStatus.OK,
    start_time: start,
    end_time: new Date(t0 + 10_600).toISOString(),
    duration_ms: 10_600,
    inputs: { task: 'Refactor the authentication module to use JWT tokens' },
    outputs: { result: 'Successfully refactored auth module. Created 3 new files, modified 8 existing files.' },
    attributes: { 'sdk': 'claude-agent-sdk', 'model': 'claude-3-5-sonnet' },
    token_usage: null,
    model: null,
    cost_usd: null,
    error: null,
    children: [llm1, llm2],
  }

  llm1.parent_span_id = rootSpan.span_id
  llm2.parent_span_id = rootSpan.span_id

  const p = 3_200 + 4_100
  const c = 820 + 1_050
  const total = p + c
  const cost = (total / 1000) * 0.003

  return {
    trace_id: traceId,
    name: 'Code Refactoring: JWT Auth Module',
    agent_type: 'Claude Agent SDK',
    status: SpanStatus.OK,
    start_time: start,
    end_time: new Date(t0 + 10_600).toISOString(),
    duration_ms: 10_600,
    total_tokens: total,
    prompt_tokens: p,
    completion_tokens: c,
    total_cost_usd: cost,
    span_count: 5,
    error: null,
    spans: [rootSpan, llm1, llm2, tool1, tool2],
    root_span: rootSpan,
  }
}

// ─── assemble 20+ traces ─────────────────────────────────────────────────────

export const MOCK_TRACES: Trace[] = [
  buildLangChainTrace('trace-lc-001', 5),
  buildCrewAITrace('trace-ca-001', 12),
  buildAutoGenTrace('trace-ag-001', 18),
  buildClaudeTrace('trace-cl-001', 25),
  buildLangChainTrace('trace-lc-002', 35, SpanStatus.ERROR),
  buildCrewAITrace('trace-ca-002', 48),
  buildAutoGenTrace('trace-ag-002', 60, SpanStatus.ERROR),
  buildClaudeTrace('trace-cl-002', 75),
  buildLangChainTrace('trace-lc-003', 90),
  buildCrewAITrace('trace-ca-003', 110, SpanStatus.ERROR),
  buildAutoGenTrace('trace-ag-003', 130),
  buildClaudeTrace('trace-cl-003', 150),
  buildLangChainTrace('trace-lc-004', 180),
  buildCrewAITrace('trace-ca-004', 200),
  buildAutoGenTrace('trace-ag-004', 220),
  buildClaudeTrace('trace-cl-004', 240),
  buildLangChainTrace('trace-lc-005', 280),
  buildCrewAITrace('trace-ca-005', 310, SpanStatus.ERROR),
  buildAutoGenTrace('trace-ag-005', 340),
  buildLangChainTrace('trace-lc-006', 380),
  buildCrewAITrace('trace-ca-006', 420),
  buildAutoGenTrace('trace-ag-006', 460),
  buildClaudeTrace('trace-cl-005', 500),
]

// ─── stats ───────────────────────────────────────────────────────────────────

function generateHourlyStats(): HourlyStat[] {
  const stats: HourlyStat[] = []
  for (let h = 23; h >= 0; h--) {
    const hour = new Date(Date.now() - h * 3_600_000)
    const hourStr = hour.toISOString().slice(0, 13) + ':00:00Z'
    const baseTraces = 3 + Math.floor(Math.random() * 8)
    const errCount = Math.floor(Math.random() * 2)
    const prompt = baseTraces * (800 + Math.floor(Math.random() * 2000))
    const completion = baseTraces * (200 + Math.floor(Math.random() * 800))
    stats.push({
      hour: hourStr,
      trace_count: baseTraces,
      total_tokens: prompt + completion,
      prompt_tokens: prompt,
      completion_tokens: completion,
      total_cost_usd: ((prompt + completion) / 1000) * 0.004,
      error_count: errCount,
    })
  }
  return stats
}

export function getMockStats(): Stats {
  const totalTraces = MOCK_TRACES.length
  const errTraces = MOCK_TRACES.filter(t => t.status === SpanStatus.ERROR).length
  const totalCost = MOCK_TRACES.reduce((s, t) => s + t.total_cost_usd, 0)
  const totalTokens = MOCK_TRACES.reduce((s, t) => s + t.total_tokens, 0)
  const avgDuration = MOCK_TRACES.reduce((s, t) => s + (t.duration_ms ?? 0), 0) / totalTraces

  return {
    total_traces: totalTraces,
    traces_last_24h: 18,
    avg_duration_ms: Math.round(avgDuration),
    total_cost_usd: totalCost,
    total_cost_last_24h: totalCost * 0.7,
    error_rate: errTraces / totalTraces,
    total_tokens: totalTokens,
    tokens_last_24h: Math.round(totalTokens * 0.6),
    top_models: [
      { model: 'gpt-4o', count: 12, cost_usd: totalCost * 0.45 },
      { model: 'claude-3-5-sonnet-20241022', count: 8, cost_usd: totalCost * 0.32 },
      { model: 'gpt-4o-mini', count: 6, cost_usd: totalCost * 0.15 },
    ],
    agent_type_breakdown: [
      { agent_type: 'LangChain', count: 6 },
      { agent_type: 'CrewAI', count: 7 },
      { agent_type: 'AutoGen', count: 6 },
      { agent_type: 'Claude Agent SDK', count: 5 },
    ],
    hourly_stats: generateHourlyStats(),
  }
}
