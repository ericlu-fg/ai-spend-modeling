# AI Spend Modeling — Context Handoff (2026-08-14)

## Goal
Build a training dataset to predict testing-agent LLM spend, joining Postgres
(features, scoping-time info) to LangSmith cost data (labels). Reconcile with
Josh Poresky's existing methodology and cost model.

## Where things live
- **Notion**: ["Testing Agent Spend Data"](https://app.notion.com/p/3bbadc3e6ca3802e88e4ede62e9d5da3) — Josh's methodology, funnel counts, access notes. Source of truth for open questions.
- **This repo** (`~/Dev/ai-spend-modeling/`):
  - `data/testing_agent_langsmith_runs.duckdb` — local DuckDB file, table `runs`, already loaded (see below). ~18.7GB.
  - `try again.md` — Josh's actual production cost model (Ridge regression equations for General/Sample runs, imputed-vs-observed procedure count). **Not yet reconciled against our Postgres/S3 findings.** His training CSV lives only at `/Users/josh2/Documents/testing-agent-cost-training-data.csv` (his machine, not ours).

## The two data sources
**Postgres** (4 regional replicas, `fg-production-db`/`-eu`/`-ca`/`-ap` SSO profiles, all ViewOnly) has the feature side:
- `ai_pipelines` where `entity_type='testing_workspace'` = Testing Agents.
- `ai_pipeline_executions.langsmith_thread_id`, `ai_pipeline_execution_steps.langsmith_run_id` = join keys to LangSmith.
- No cost/token data in Postgres at all — that's LangSmith-only.
- `langsmith_run_id`/`thread_id` only populated from ~May 2026 onward (April was 0.3% coverage) — **this is the binding constraint on start date**, not whatever LangSmith itself has.

**LangSmith export → S3** has the label side (cost/tokens):
- Bucket `fg-langsmith-exports`, **staging** AWS account (352214617171), `us-west-2`.
- Path: `test-export/v2/export_id=.../tenant_id=.../session_id=<agent>/resource=runs/year=/month=/day=/*.parquet`
- Also `dims/agents/agents.csv` (session_id → agent_name) and `dims/firms/firms.csv` (firm_id → firm_name, ~180 rows, includes demo/test entries but is NOT a curated exclusion list).
- Coverage: March–July 2026 across the whole bucket. Testing-agent specifically: **April 9 – July 29 2026**.
- Someone already built Athena views over this (`langsmith.langsmith_spend_agg`, `langsmith_spend`, deduped + flattened + name-joined) — see the Notion runbook linked from the doc above. **ViewOnly staging role cannot use them** (`glue:GetDatabases`, `glue:GetTables`, `athena:StartQueryExecution` all denied, verified 2026-08-13) — an access request is still open for this.

## What's loaded right now
`~/Dev/ai-spend-modeling/data/testing_agent_langsmith_runs.duckdb`, table `runs`:
- Loaded from `session_id=09cf6255-d4d5-40a0-b30d-53fdc3149b86` (= `testing-agent`, per `dims/agents/agents.csv`).
- **10,855,336 rows**, 10,854,457 distinct `id` (near-zero dupes for this session — the ~5% dedup issue mentioned in Athena docs may be elsewhere).
- Range: 2026-04-09 to 2026-07-29. Total `total_cost` across all rows: **$614,285.26** (this is raw/all LLM calls in the session, not deduped to Josh's methodology — no control/engagement filtering applied yet).
- Schema: `id, name, start_time, end_time, extra (JSON, VARCHAR), tags, run_type, is_root, session_id, trace_id, status, total_tokens, prompt_tokens, completion_tokens, total_cost, prompt_cost, completion_cost, first_token_time, day, export_id, month, resource, tenant_id, year`.
- `id` is almost certainly the join key matching Postgres `ai_pipeline_execution_steps.langsmith_run_id` — **not yet verified**, this is the next real step (join-yield check).
- `extra` (JSON) likely holds `file_revision_ids` (evidence docs attached) — flagged earlier as probably the dominant cost driver feature, not yet extracted from this table.

## How to reload / query more of it
```bash
aws sso login --profile fg-devel                      # opens browser, needed first
eval "$(aws configure export-credentials --profile fg-devel --format env)"
cd ~/Dev/ai-spend-modeling
duckdb data/testing_agent_langsmith_runs.duckdb
```
```sql
INSTALL httpfs; LOAD httpfs;
CREATE SECRET (TYPE s3, PROVIDER credential_chain, CHAIN 'env', REGION 'us-west-2');
-- runs table is already populated; query it directly, no AWS needed for that.
-- to load a different agent's session, swap the session_id in this glob:
CREATE TABLE other_agent_runs AS
SELECT * FROM read_parquet(
  's3://fg-langsmith-exports/test-export/v2/*/*/session_id=<id>/**/*.parquet',
  hive_partitioning := true
);
```

## Open items (priority order)
1. Confirm real start date w/ Josh/Nick (Postgres says ~May floor; his doc says "April 15?").
2. Get actual demo/test firm exclusion list (not derivable — `firms.csv` is just a naming dim).
3. Confirm test-procedure column pattern (`%agent test%procedure%`) matches Josh's intent.
4. Check whether missing thread IDs (~5% Postgres-side) are random or systematic.
5. Check CA/EU/AP Postgres coverage before committing to a start date.
6. Move off interactive Metabase SQL — filter chain times out; likely needs dbt.
7. **New**: verify join yield between Postgres `langsmith_run_id` and this `runs.id`.
8. **New**: reconcile `try again.md` (Josh's live Ridge model) against these findings — his model may already answer #1 and #3.
9. Athena access still blocked for ViewOnly — follow up if the deduped/joined views are wanted over raw DuckDB reconstruction.
