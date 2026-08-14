## EDA Methodology
Combine the test-agent traces in Langsmith with the Fieldguide traces in Postgres.


### Dataset
#### Langsmith Runs S3
Gives us the cost label for each run. 

`data/testing_agent_langsmith_runs.duckdb` was created by:

Python script ran to extract only test-agent runs from **Langsmith**

```python
INSTALL httpfs; LOAD httpfs;
CREATE SECRET (TYPE s3, PROVIDER credential_chain, CHAIN 'env', REGION 'us-west-2');

CREATE TABLE runs AS
SELECT * FROM read_parquet(
  's3://fg-langsmith-exports/test-export/v2/*/*/session_id=09cf6255-d4d5-40a0-b30d-53fdc3149b86/**/*.parquet',
  hive_partitioning := true
);
```

`runs` table schema:

| Column | Type |
|---|---|
| id | varchar |
| name | varchar |
| start_time | timestamp with time zone |
| end_time | timestamp with time zone |
| extra | varchar |
| tags | varchar |
| run_type | varchar |
| is_root | boolean |
| session_id | varchar |
| trace_id | varchar |
| status | varchar |
| total_tokens | uinteger |
| prompt_tokens | uinteger |
| completion_tokens | uinteger |
| total_cost | double |
| prompt_cost | double |
| completion_cost | double |
| first_token_time | timestamp with time zone |
| day | bigint |
| export_id | varchar |
| month | bigint |
| resource | varchar |
| tenant_id | varchar |
| year | bigint |

#### Testing Agent Executions Postgres
Gives us each testing-agent execution segmented by Fieldguide-level info (which firm, which agent)

`data/testing_agent_executions_postgres.csv` was created by:

Query run in Metabase (production database `67`) against **Postgres**, deduped to the latest completed execution per control and filtered to the June 30 – July 28, 2026 window.

```sql
WITH ranked AS (
  SELECT
    x.id AS execution_id,
    x.workplan_row_id,
    x.engagement_id,
    x.langsmith_thread_id,
    p.title AS agent_name,
    ROW_NUMBER() OVER (
      PARTITION BY x.workplan_row_id
      ORDER BY x.completed_at DESC, x.created_at DESC, x.id DESC
    ) AS latest_rank
  FROM ai_pipeline_executions x
  JOIN ai_pipelines p ON p.id = x.ai_pipeline_id
  WHERE x.deleted_at IS NULL
    AND x.completed_at IS NOT NULL
    AND x.workplan_row_id IS NOT NULL
    AND p.deleted_at IS NULL
    AND p.entity_type = 'testing_workspace'
)
SELECT
  r.execution_id,
  r.workplan_row_id,
  r.engagement_id,
  r.langsmith_thread_id,
  r.agent_name,
  r.latest_rank,
  c.name AS firm_name,
  e.name AS engagement_name
FROM ranked r
JOIN engagements e ON e.id = r.engagement_id AND e.deleted_at IS NULL
JOIN companies c ON c.id = e.firm_owner_company_id AND c.deleted_at IS NULL
WHERE r.latest_rank = 1
  AND r.completed_at >= TIMESTAMPTZ '2026-06-30'
  AND r.completed_at <  TIMESTAMPTZ '2026-07-29'
  AND e.name NOT ILIKE '%DO NOT USE%'
ORDER BY r.completed_at;
```

`execution_id == langsmith_thread_id` in 8,174/8,175 executions checked (the one exception is a `NULL`, not a mismatch) — confirmed this is the correct join key back to the LangSmith `runs` table's `thread_id` metadata, not `trace_id` (one execution spans ~6.9 traces on average).

Schema:

| Column | Type |
|---|---|
| execution_id | uuid |
| workplan_row_id | uuid |
| engagement_id | bigint |
| langsmith_thread_id | uuid |
| agent_name | text |
| latest_rank | bigint |
| firm_name | text |
| engagement_name | text |

#### AI Pipeline Execution Steps Postgres

Gives us what actually happened inside of an execution from Fieldguide POV to turn into features.
i.e. which documents were selected, which procedures, which samples.

```sql
SELECT
  s.ai_pipeline_execution_id AS execution_id,
  s.id AS step_id,
  s.langsmith_run_id,
  ps.endpoint,
  ps.sequence_id,
  s.created_at AS step_created_at,
  COALESCE(
    s.output ->> 'population_items_table_id',
    s.input ->> 'population_items_table_id'
  ) AS population_items_table_id,
  s.output -> 'file_revision_ids' AS file_revision_ids,
  s.output #>> '{trigger_context_snapshot,column_selectors,testing_procedure_column_id,value}' AS procedure_raw,
  s.output ->> 'testing_procedure_column_id' AS procedure_column_id
FROM ai_pipeline_execution_steps s
JOIN ai_pipeline_steps ps ON ps.id = s.ai_pipeline_step_id
WHERE s.created_at >= TIMESTAMPTZ '2026-06-29'
  AND s.created_at <  TIMESTAMPTZ '2026-07-30'
  AND s.deleted_at IS NULL
  AND ps.deleted_at IS NULL
ORDER BY s.id
LIMIT 2000 OFFSET :n;  -- paginated across 32 calls, offsets 0, 2000, ..., 62000
```

`file_revision_ids` and `procedure_raw` are only non-null on whichever row is the actual "Set Context" step — `NULL` on every other step type, which is expected.

`langsmith_run_id` equals `step_id` in every row sampled — another naming convention worth relying on, not yet exhaustively verified across the full pull.

Schema:

| Column | Type |
|---|---|
| execution_id | uuid |
| step_id | uuid |
| langsmith_run_id | text |
| endpoint | text |
| sequence_id | integer |
| step_created_at | timestamp with time zone |
| population_items_table_id | text |
| file_revision_ids | jsonb (array) |
| procedure_raw | text |
| procedure_column_id | text |




