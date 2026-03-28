-- Agent Observatory — ClickHouse DDL
-- Engine: ReplacingMergeTree for idempotent ingestion (deduplication by trace_id).
-- Spans are stored as a JSON string to keep the schema flexible and avoid the
-- quirks of ClickHouse Nested arrays for variable-depth structures.
-- ============================================================================

-- Create the database (idempotent)
CREATE DATABASE IF NOT EXISTS observatory;

-- ---------------------------------------------------------------------------
-- Main traces table
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS observatory.traces
(
    -- Primary identifiers
    trace_id        String                   COMMENT 'Globally unique trace UUID',
    agent_type      String      DEFAULT 'unknown'
                                             COMMENT 'Logical agent category (e.g. rag, planner)',
    agent_version   Nullable(String)         COMMENT 'Semantic version of the agent',
    session_id      Nullable(String)         COMMENT 'User / session correlation id',
    user_id         Nullable(String)         COMMENT 'End-user identifier',

    -- Timing
    start_time      Float64                  COMMENT 'Unix epoch start timestamp (seconds)',
    end_time        Nullable(Float64)        COMMENT 'Unix epoch end timestamp (seconds)',
    duration_ms     Nullable(Float64)        COMMENT 'Total duration in milliseconds',

    -- Status & outcome
    status          String      DEFAULT 'unset'
                                             COMMENT 'ok | error | unset',
    error           Nullable(String)         COMMENT 'Top-level error message',

    -- Span payload (serialised JSON array)
    spans           String      DEFAULT '[]' COMMENT 'JSON-serialised array of Span objects',

    -- Aggregate metrics (pre-computed for fast stats queries)
    total_tokens    UInt64      DEFAULT 0    COMMENT 'Sum of all span token usage',
    total_cost_usd  Float64     DEFAULT 0    COMMENT 'Sum of all span costs (USD)',

    -- Input / output payloads (optional, serialised JSON)
    input_data      Nullable(String)         COMMENT 'Root agent input (JSON)',
    output_data     Nullable(String)         COMMENT 'Root agent output (JSON)',

    -- Tagging & free-form metadata
    tags            Array(String)            COMMENT 'Freeform searchable tags',
    metadata        String      DEFAULT '{}' COMMENT 'Arbitrary key-value pairs (JSON)',

    -- Ingestion timestamp for TTL / audit
    inserted_at     DateTime    DEFAULT now() COMMENT 'Server-side ingestion timestamp'
)
ENGINE = ReplacingMergeTree()
-- Partition by month so old partitions can be detached / dropped cheaply.
PARTITION BY toYYYYMM(toDateTime(start_time))
-- Primary sort key — trace_id is the deduplication key for ReplacingMergeTree.
-- start_time is first so range scans on time windows are efficient.
ORDER BY (toDate(toDateTime(start_time)), agent_type, status, trace_id)
-- Granularity index: one mark every 8192 rows
SETTINGS index_granularity = 8192;


-- ---------------------------------------------------------------------------
-- Secondary / skip indexes for common filter patterns
-- ---------------------------------------------------------------------------

-- Fast lookup by trace_id (exact match, e.g. GET /api/traces/{id})
ALTER TABLE observatory.traces
    ADD INDEX idx_trace_id trace_id TYPE bloom_filter(0.01) GRANULARITY 1;

-- Fast filter on agent_type
ALTER TABLE observatory.traces
    ADD INDEX idx_agent_type agent_type TYPE set(100) GRANULARITY 1;

-- Fast filter on status
ALTER TABLE observatory.traces
    ADD INDEX idx_status status TYPE set(10) GRANULARITY 1;


-- ---------------------------------------------------------------------------
-- Materialised view: hourly trace counts (for fast stats endpoint)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS observatory.traces_hourly_counts
(
    hour            DateTime             COMMENT 'Truncated to the hour',
    agent_type      String,
    status          String,
    trace_count     UInt64,
    total_tokens    UInt64,
    total_cost_usd  Float64
)
ENGINE = SummingMergeTree((trace_count, total_tokens, total_cost_usd))
ORDER BY (hour, agent_type, status);

CREATE MATERIALIZED VIEW IF NOT EXISTS observatory.mv_traces_hourly
TO observatory.traces_hourly_counts
AS
SELECT
    toStartOfHour(toDateTime(start_time)) AS hour,
    agent_type,
    status,
    count()                               AS trace_count,
    sum(total_tokens)                     AS total_tokens,
    sum(total_cost_usd)                   AS total_cost_usd
FROM observatory.traces
GROUP BY hour, agent_type, status;


-- ---------------------------------------------------------------------------
-- Optional: TTL — automatically expire traces older than 90 days
-- (Uncomment to enable)
-- ---------------------------------------------------------------------------
-- ALTER TABLE observatory.traces
--     MODIFY TTL toDateTime(start_time) + INTERVAL 90 DAY;


-- ---------------------------------------------------------------------------
-- Useful queries for reference
-- ---------------------------------------------------------------------------

-- List traces (paginated, newest first):
-- SELECT trace_id, agent_type, status, duration_ms, total_tokens, total_cost_usd
-- FROM observatory.traces
-- WHERE agent_type = 'rag' AND status = 'ok'
-- ORDER BY start_time DESC
-- LIMIT 20 OFFSET 0
-- SETTINGS final = 1;

-- Aggregate stats:
-- SELECT
--     count()                           AS total_traces,
--     avg(duration_ms)                  AS avg_duration_ms,
--     sum(total_tokens)                 AS total_tokens,
--     sum(total_cost_usd)               AS total_cost_usd,
--     countIf(status = 'error') / count() AS error_rate
-- FROM observatory.traces
-- SETTINGS final = 1;

-- Hourly counts (last 24 h) via materialised view:
-- SELECT hour, sum(trace_count) AS cnt
-- FROM observatory.traces_hourly_counts
-- WHERE hour >= now() - INTERVAL 24 HOUR
-- GROUP BY hour
-- ORDER BY hour;
