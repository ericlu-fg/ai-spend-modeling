## EDA Methodology
Combine the test-agent traces in Langsmith with the Fieldguide traces in Postgres.


### Data filtering/manipulation
#### `runs` table from Langsmith:
Gives us the cost label for each run. 

- Dropped 3.9% (1644/42148) of traces that have no `thread_id`, then created `thread_summary` table keyed on threads: 8,470 rows.
- Dropped 2.7% (229/8470) starting in the July 14–17 outage window. 8,241 remain.
- Nulled 5.6% (460/8241) of the remaining threads that had a cost-bearing (llm/tool) row with an error/pending status.
- Kept threads with 0 cost-bearing rows, except nulled 12 more where `total_cost == 0` but `n_steps > 1` — a step beyond `setExecutionContext` was attempted (per Postgres) but errored at the app level before any LangSmith run was created.

End result: **7,339 rows** of clean Langsmith execution cost data.


#### `testing_agent_executions_postgres.csv` from Postgres
Gives us each testing-agent execution segmented by Fieldguide-level info (which firm, which agent)

- Excluded firms with "sandbox", "demo", "fieldguide"
- One-hot encoded compliance type


#### `ai_pipeline_execution_steps_raw.csv` from Postgres
Gives us what actually happened inside of an execution from Fieldguide POV to turn into features.
i.e. which documents were selected, which procedures, which samples.

- One-hot encoded V1 vs. V2 testing agents
- One-hot encoded General vs. Population testing
- Parsed `procedure_count` from `procedure_raw` via Josh's `count_procedures()` fallback order

#### `document_size_by_execution.csv` and `sample_count_by_execution.csv` from Postgres
Merges in document size & sample data

- Left-merged `document_size_by_execution.csv` on `execution_id`; converted bytes -> MiB
- Left-merged `sample_count_by_execution.csv` on `execution_id`; forced to 0 for non-`POP` executions

#### `char_counts.csv` from S3:
Give us the actual character count for documents from `file_revision_id`

Fetches actual JSON content from `fg-storage`, parses it (list of {chunk_type, chunk_id, markdown_content}, and sums the length of markdown_content) across all chunks



#### Sample-mapping-inheritance flag
Excludes Sample-mode executions where `ai-inherit-sample-mapping` was active, mirroring Josh's `excluded_flag_active` treatment (`try again (from Josh).md:89, 639-646`) — a flag-active run reuses a previously-saved sample-to-document mapping instead of doing fresh classification, so it's not representative of the work the Sample model is meant to price.

- Resolved point-in-time enabled/disabled status per execution (company OR engagement level, as of the Sample "Identify Evidence" step) from `data/raw_pulls/sample_mapping_flag_events.csv` (`feature_flags` + `feature_flag_audit_logs` + `company_feature_flags` + `engagement_feature_flags`) joined via `data/raw_pulls/engagement_firm_owner.csv` (`engagements.firm_owner_company_id`)
- Dropped 8/647 `POP == 1` executions where the flag was active



#### Miscellaneous callouts.
- 07/14-07/17: near-total Langsmith cost-pipeline breakage. Coverage drops to ~4-14%, and executions completed in this range have only partial information per thread.



### Datasets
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

`data/testing_agent_executions_postgres.csv` was created by:

Query run in Metabase against **Postgres**, deduped to the latest completed execution per control and filtered to the June 30 – July 28, 2026 window.

```sql
WITH ranked AS (
  SELECT
    x.id AS execution_id,
    x.workplan_row_id,
    x.engagement_id,
    x.langsmith_thread_id,
    x.completed_at,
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
    AND p.entity_type = 'testing_workspace' -- audit-framework tagged pipeline.
)
SELECT
  r.execution_id,
  r.workplan_row_id,
  r.engagement_id,
  r.langsmith_thread_id,
  r.completed_at,
  r.agent_name,
  r.latest_rank,
  c.name AS firm_name,
  e.name AS engagement_name
FROM ranked r
JOIN engagements e ON e.id = r.engagement_id AND e.deleted_at IS NULL
JOIN companies c ON c.id = e.firm_owner_company_id AND c.deleted_at IS NULL
WHERE (
  r.execution_id IN ( -- 6 Genpact POC executions Josh flagged as a real customer,
                       -- not demo data -- bypass the demo-name filter for these
    '2a88f328-661f-46d8-bbb7-e262b3a1228c', '406934e9-12da-4812-96d2-25ce0a484fd3',
    '3c93d06d-a3b9-48f6-82ef-bdeac54afbae', '4f1879e4-c681-4081-8e56-690cbd292c7b',
    '6fcb72a2-30a9-4b73-9066-d5f888eeff70', '23cda749-b1d3-475e-a4eb-c242974faafa'
  )
  OR (
    r.latest_rank = 1
    AND r.completed_at >= TIMESTAMPTZ '2026-06-30'
    AND r.completed_at <  TIMESTAMPTZ '2026-07-29'
    AND e.name NOT ILIKE '%DO NOT USE%'
    AND c.name NOT ILIKE '%demo%'
    AND c.name NOT ILIKE '%sandbox%'
    AND c.name NOT ILIKE '%fieldguide%'
  )
)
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

This raw file is a superset of the known testing-agent execution set (16,533 distinct execution_ids vs. 5,004 known ones). Checked what the extra 11,534 actually are, on a random sample of 300: **~49% are a genuinely different `entity_type`** (`sheets`, an unrelated Fieldguide product), and **~51% are still `entity_type = 'testing_workspace'`** but excluded from `testing_agent_executions_postgres.csv` by its own stricter filters (lost the `latest_rank = 1` tiebreak, fell just outside the exact date window, or a `DO NOT USE` engagement) — not because they're a different pipeline type. So filtering this file down to the known execution set is doing double duty: dropping unrelated products *and* re-applying dedup/date/exclusion logic already baked into the executions query.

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


#### Document Size & Sample Count Postgres

Resolves `file_revision_ids` → `document_mib` and `population_items_table_id` → `sample_count`, both pulled via the Metabase SQL connector.

`data/raw_pulls/document_size_by_execution.csv` (10,548 executions) was created by aggregating per-execution byte size via a correlated subquery (not `GROUP BY` — that made Postgres materialize the whole result before applying `LIMIT`, and timed out):

```sql
SELECT
  s.ai_pipeline_execution_id::text AS execution_id,
  jsonb_array_length(s.output -> 'file_revision_ids') AS document_count,
  (
    SELECT COALESCE(SUM(COALESCE(fr.size, fo.size, 0)), 0)
    FROM jsonb_array_elements_text(s.output -> 'file_revision_ids') AS rev(value)
    LEFT JOIN file_revisions fr ON fr.id = rev.value::uuid
    LEFT JOIN file_objects fo ON fo.id = fr.file_object_id
  ) AS document_size_bytes,
  (
    SELECT count(*) FILTER (WHERE fr.id IS NULL)
    FROM jsonb_array_elements_text(s.output -> 'file_revision_ids') AS rev(value)
    LEFT JOIN file_revisions fr ON fr.id = rev.value::uuid
  ) AS unresolved_document_count
FROM ai_pipeline_execution_steps s
JOIN ai_pipeline_steps ps ON ps.id = s.ai_pipeline_step_id
WHERE ps.endpoint = 'setExecutionContext'
  AND s.created_at >= TIMESTAMPTZ '2026-06-29'
  AND s.created_at <  TIMESTAMPTZ '2026-07-30'
  AND s.deleted_at IS NULL
  AND ps.deleted_at IS NULL
ORDER BY s.id
LIMIT 2000 OFFSET :n;  -- paginated across 6 pages (10,550 setExecutionContext rows)
```

`data/raw_pulls/sample_count_by_execution.csv` (2,148 executions) was created similarly, then reduced locally to the first `population_items_table_id` per execution by `sequence_id`:

```sql
SELECT
  s.ai_pipeline_execution_id::text AS execution_id,
  ps.sequence_id,
  COALESCE(s.output->>'population_items_table_id', s.input->>'population_items_table_id') AS population_items_table_id,
  (
    SELECT count(*) FROM ai_message_table_rows mr
    WHERE mr.deleted_at IS NULL
      AND mr.ai_message_table_id = COALESCE(s.output->>'population_items_table_id', s.input->>'population_items_table_id')::uuid
  ) AS sample_count
FROM ai_pipeline_execution_steps s
JOIN ai_pipeline_steps ps ON ps.id = s.ai_pipeline_step_id
WHERE COALESCE(s.output->>'population_items_table_id', s.input->>'population_items_table_id') IS NOT NULL
  AND s.created_at >= TIMESTAMPTZ '2026-06-29'
  AND s.created_at <  TIMESTAMPTZ '2026-07-30'
  AND s.deleted_at IS NULL
  AND ps.deleted_at IS NULL
ORDER BY s.id
LIMIT 2000 OFFSET :n;  -- paginated across 4 pages (7,953 rows)
```

Both merged into `data/training_table.parquet` (3,946 rows, 26 columns): `document_mib` covers 3,864/3,946 rows (97.9%); `sample_count` is 0 for General/DesignAndImplementation/Other (no population testing occurs), populated for Sample.

#### Sample Mapping Inheritance Flag Postgres

Resolves whether `ai-inherit-sample-mapping` was active for a given execution, mirroring Josh's point-in-time `LATERAL` join logic (`try again (from Josh).md:419-436, 514-559`).

`data/raw_pulls/sample_mapping_flag_events.csv` (37 rows, one flag) unions three sources into a single enable/disable timeline per company or engagement:

```sql
WITH flag AS (
  SELECT id FROM feature_flags WHERE name = 'ai-inherit-sample-mapping' AND deleted_at IS NULL LIMIT 1
)
SELECT 'company' AS target_type, l.target_id::text AS target_id, l.action, l.created_at
FROM feature_flag_audit_logs l JOIN flag f ON f.id = l.feature_flag_id
WHERE l.target_type = 'company'
UNION ALL
SELECT 'engagement', l.target_id::text, l.action, l.created_at
FROM feature_flag_audit_logs l JOIN flag f ON f.id = l.feature_flag_id
WHERE l.target_type = 'engagement'
UNION ALL
SELECT 'company', cf.company_id::text, 'enabled', cf.created_at
FROM company_feature_flags cf JOIN flag f ON f.id = cf.feature_flag_id
UNION ALL
SELECT 'engagement', ef.engagement_id::text, 'enabled', ef.created_at
FROM engagement_feature_flags ef JOIN flag f ON f.id = ef.feature_flag_id
ORDER BY target_type, target_id, created_at;
```

`data/raw_pulls/engagement_firm_owner.csv` (87 rows) resolves `engagement_id → firm_owner_company_id` for every engagement with a `POP == 1` execution, since the flag can be set at either grain:

```sql
SELECT id AS engagement_id, firm_owner_company_id
FROM engagements
WHERE id IN (...);
```

In the notebook: for each `POP == 1` execution, resolve enabled/disabled as of its Sample "Identify Evidence" step timestamp (company OR engagement, most-recent-event-at-or-before wins; a later "disabled" event implies it was on before that) — `sample_mapping_filter_status` lands on `not_applicable_general` (General), `excluded_flag_active`, or `eligible_flag_off`. 8/647 `POP == 1` rows were flag-active and dropped.

#### Character counts per document
`fg-storage` S3 bucket accessed w/ `fg-production-db` AWS profile.
- Keys look like: 
  - `production/company/<id>/<uuid>-agent-json.json` or
  - `production/request/<id>/<uuid>-agent-json.json`