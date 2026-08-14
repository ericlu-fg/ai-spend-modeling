# Testing Agent Cost Model

## Goal

Predict the dollar cost of a testing-agent run immediately before it runs.

General and Sample runs use separate equations. Each has two versions:

1. **Imputed:** use the real procedure count when known; otherwise use a documented average.
2. **Observed-only:** train only on runs whose exact procedure count is known. Unknown rows are excluded

“Known” means `observed_procedure_count` is populated. A number in `procedure_count_used` can be either observed or imputed, so it does not by itself mean the procedure count was known.

## Current Snapshot

Generated on **2026-08-10 ET** from the latest completed run per control since July 30, plus the original calibration executions.

| Item                                                                          | Count |
| ----------------------------------------------------------------------------- | ----: |
| Dataset rows                                                                  | 1,909 |
| Rows with complete LangSmith cost attribution                                 | 1,869 |
| Complete-cost rows excluded for an error/pending root                         |    53 |
| Successful Sample rows excluded because sample-mapping inheritance was active |     8 |
| Training-eligible rows                                                        | 1,808 |
| Eligible rows with observed procedures                                        |   810 |
| Eligible rows requiring an average                                            |   998 |
| Rows excluded because cost attribution was incomplete                         |    40 |

The auditable row-level dataset is [testing-agent-cost-training-data.csv](/Users/josh2/Documents/testing-agent-cost-training-data.csv). It includes the engagement/control, actual agent name, inputs, procedure source, actual cost, execution ID, engagement link, the main LangSmith thread, and the separate Run AI Prompt trace.

## Current Equations

These coefficients are calculated automatically with positive Ridge linear regression. They are not hand-tuned.

### General — imputed procedures

`Cost = 0.4969 + (0.1818 × documents) + (0.0567 × document MiB) + (0.1788 × procedures)`

### General — observed procedures only

`Cost = 0.6839 + (0.1246 × documents) + (0.1290 × document MiB) + (0.1222 × procedures)`

### Sample — imputed procedures

`Cost = 2.1900 + (0.1762 × documents) + (0.0536 × document MiB) + (0.5472 × samples) + (0.6353 × procedures)`

### Sample — observed procedures only

`Cost = 13.4345 + (0.0446 × documents) + (0.0008 × document MiB) + (0.0608 × samples) + (0.1469 × procedures)`

## Like-for-Like Accuracy

Both versions were tested on the same held-out rows where procedures were actually observed.

| Mode    | Version       | Training rows | Holdout rows |             MAE |   RMSE | Median % error | R² |
| ------- | ------------- | ------------: | -----------: | --------------: | -----: | -------------: | --: |
| General | Imputed       |         1,318 |           68 |   $1.48 | $2.48 |  78.5% |           0.50 |     |
| General | Observed-only |           564 |           68 |   $1.85 | $3.33 |  66.1% |           0.11 |     |
| Sample  | Imputed       |           400 |           17 |   $8.02 | $9.56 | 310.8% |          -2.78 |     |
| Sample  | Observed-only |           161 |           17 | $11.93 | $12.11 | 591.2% |          -5.06 |     |

The imputed version is better for both modes on this holdout. Sample still generalizes poorly: its negative R² means that, on these 17 rows, it performed worse than simply predicting their average cost. None of these equations is production-ready.

## Measurements

| Field               | Measurement                                                                                                                                                                                                                                                                               |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Mode                | Executed endpoint containing`populationTesting` = Sample; otherwise an endpoint containing `generalTesting` = General.                                                                                                                                                                |
| Documents           | Count of file revision IDs frozen in the run’s Set Context output.                                                                                                                                                                                                                       |
| Document size       | Sum of the stored sizes of those exact revisions, converted to MiB.                                                                                                                                                                                                                       |
| Samples             | Non-deleted rows in the run’s saved population-items table. General uses 0.                                                                                                                                                                                                              |
| Procedures          | Exact selected sheet value frozen in Set Context, never procedures generated later by the agent.                                                                                                                                                                                          |
| Sample-mapping flag | Historical state of`ai-inherit-sample-mapping` at the Sample Identify Evidence step, reconstructed from firm-company and engagement feature-flag events.                                                                                                                                |
| Page count          | Always blank and excluded for now.                                                                                                                                                                                                                                                        |
| Actual cost         | Main LangSmith thread root costs**plus** the separate Run AI Prompt root cost. Normal steps use their stored LangSmith run IDs; `runAIPrompt` is resolved through its exact Temporal workflow ID. Child citation/model calls are already included in each root’s `total_cost`. |

The CSV links `main_langsmith_thread_url` to the complete set of primary testing-agent steps. Because Run AI Prompt is traced in a different LangSmith project, `run_ai_prompt_trace_url` links it separately. `actual_cost` combines both; the underlying IDs remain in the CSV for auditing.

The model uses only rows for which every executed step can be attributed **and every LangSmith root has terminal `success` status**. Pending and errored roots remain in the audit CSV but are excluded from averages and model fitting. A Fieldguide execution `completed_at` value alone is not proof of a successful full run.

The program does not assume every pipeline has the same number of steps: some valid pipelines have four direct roots plus Run AI Prompt, while others have five directly linked roots and no separate Run AI Prompt step. Cached pending roots are refreshed on later runs so their cost is not frozen before completion.

For Sample runs, `ai-inherit-sample-mapping` changes the work being priced because previously saved sample-to-document mappings can bypass classification. Flag-active Sample runs therefore remain in the CSV for audit, labeled `excluded_flag_active`, but are excluded from procedure averages, holdouts, and both Sample model variants. General runs are unaffected. The current Sample equations consequently predict only the flag-off/full-classification path and should not be used for a future flag-on run.

## Metabase Table Map

Metabase is queried against production database `67`. These tables provide run metadata and model inputs; cost is added separately from LangSmith

| Table                           | What it returns for the dataset                                                                                                                                               |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ai_pipeline_executions`      | Execution ID, completion time, engagement, control row, pipeline ID, LangSmith thread ID and execution group ID; also identifies the latest completed run per control         |
| `ai_pipelines`                | Actual testing-agent pipeline name and confirmation that the entity type is`testing_workspace`; the agent name is the only source used to classify SOC, PCI, HITRUST or SOX |
| `ai_pipeline_execution_steps` | Executed steps, each step's LangSmith run ID, Set Context output, population-items table ID and timing used to evaluate the sample-mapping flag at run time                   |
| `ai_pipeline_steps`           | Step endpoint and sequence; used to classify General versus Sample and identify Set Context, Identify Evidence and Run AI Prompt                                              |
| `engagements`                 | Engagement ID and name, firm owner, client company, engagement template and primary framework                                                                                 |
| `companies`                   | Firm and client names; also supports the documented firm exclusions                                                                                                           |
| `workplan_rows`               | Connects the executed control row to its workplan                                                                                                                             |
| `workplans`                   | Workplan ID and name used in the engagement link and audit trail                                                                                                              |
| `workplan_templates`          | Workplan template ID and name retained for later segmentation and auditing                                                                                                    |
| `workplan_columns`            | Resolves the exact procedure-column ID selected at run time to its column title                                                                                               |
| `workplan_section_rows`       | Most recent visible user-defined control key for the executed row                                                                                                             |
| `frameworks`                  | Primary framework title retained as descriptive metadata; it never overrides the agent-name service line                                                                      |
| `feature_flags`               | Resolves the exact`ai-inherit-sample-mapping` flag ID                                                                                                                       |
| `feature_flag_audit_logs`     | Historical enable and disable events used to reconstruct flag state when Sample Identify Evidence ran                                                                         |
| `company_feature_flags`       | Firm-level assignment history for the sample-mapping flag                                                                                                                     |
| `engagement_feature_flags`    | Engagement-level assignment history for the sample-mapping flag                                                                                                               |
| `file_revisions`              | Stored byte size for each exact file revision frozen in Set Context                                                                                                           |
| `file_objects`                | Fallback file size and S3`agent_json_path` for extracted-text and image enrichment                                                                                          |
| `ai_message_table_rows`       | Number of non-deleted samples in the run's saved population-items table                                                                                                       |

The main SQL is in `feature_sql()` in the embedded program below. `hydrate_document_and_sample_counts()` runs the follow-up queries for document size, agent JSON path and sample count

LangSmith is not a Metabase table. It supplies actual dollar cost, root status and trace links after the Metabase rows are assembled

## Eligibility and Classification

- Require complete cost attribution and successful terminal status for every LangSmith root. Exclude any execution with an error, pending root, missing root, or ambiguous Run AI Prompt match.
- Exclude Sample executions where `ai-inherit-sample-mapping` was active at the Identify Evidence step. Keep them in the audit CSV; do not exclude General executions based on this flag.
- For the new July 30-and-later backfill, the executed `ai_pipelines.title` must contain exactly one separate-word service line: SOC, PCI, HITRUST, or SOX.
- Derive `model_service_line` only from that agent name. Other engagement/template/framework fields are logged but never override it.
- Exclude demo/test firms and new Baker Tilly or Protiviti rows. The original audited calibration executions remain.
- Keep `agent_variant` separate: ROC, SAQ, P+P, or Implemented when present in the agent name.
- Use the most recent completed testing-workspace execution per control.

## Procedure Rules

Only these exact selected column titles create an observed procedure count:

- Non-HITRUST: `Agent Test Procedures`
- HITRUST P+P: `P+P Agent Test Procedures`
- HITRUST Implemented/Implementation: `Implemented Agent Test Procedures`

Capitalization variants and aliases do not qualify.

For the imputed version, missing values use the first available average below:

1. Same agent name + workplan template + mode, with at least five observed rows.
2. Same agent-name-derived service line + mode, with at least five observed rows.
3. Same mode across all observed training rows.

The CSV records `observed_procedure_count`, `procedure_count_used`, `procedure_count_source`, `procedure_average_group_size`, `root_status_summary`, `all_roots_success`, and `root_eligibility_status` separately. During accuracy testing, averages are calculated from clean training rows only so the holdout cannot leak into the model.

## Model Method

- Split by engagement so controls from a held-out engagement cannot leak into training.
- Use the same observed-procedure holdout for the imputed and observed-only versions.
- Standardize inputs and fit positive Ridge regression.
- Select the Ridge penalty automatically with grouped cross-validation.
- Report MAE, RMSE, median absolute percentage error, and R².

```bash
/usr/local/bin/python3 /Users/josh2/Documents/testing_agent_cost_pipeline.py
```

The script reads Metabase, resolves LangSmith costs, rewrites the CSV/results, and retrains all four equations. Successful LangSmith matches are checkpointed locally.

<details>
<summary>Actual regression and data-refresh program</summary>

```python
#!/usr/bin/env python3
"""Refresh the testing-agent cost dataset and fit both procedure variants.

The script is intentionally self-contained so the exact program can also be
embedded in testing-agent-cost-model-methodology.md.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd
import requests
from langsmith import Client
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GridSearchCV, GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


BASE_DIR = Path(__file__).resolve().parent
DATA_CSV = BASE_DIR / "testing-agent-cost-training-data.csv"
RESULTS_JSON = BASE_DIR / "testing-agent-cost-model-results.json"
CACHE_JSON = BASE_DIR / ".testing-agent-cost-langsmith-cache.json"
DATABASE_ID = 67
START_AT = "2026-07-30"
LANGSMITH_ORG_ID = "749b9c7b-a380-4287-844f-f446debe248c"

# These are the original hand-audited calibration executions. They stay in the
# dataset even when they predate the current backfill window or belong to a
# demo/Baker Tilly firm. New Baker Tilly and Protiviti rows remain excluded.
CALIBRATION_EXECUTION_IDS = [
    "6fcb72a2-30a9-4b73-9066-d5f888eeff70",
    "4f1879e4-c681-4081-8e56-690cbd292c7b",
    "2a88f328-661f-46d8-bbb7-e262b3a1228c",
    "406934e9-12da-4812-96d2-25ce0a484fd3",
    "23cda749-b1d3-475e-a4eb-c242974faafa",
    "3c93d06d-a3b9-48f6-82ef-bdeac54afbae",
    "7788d2f7-1b44-4410-998b-e7fa087f85c7",
    "bbc70da4-45ad-40f0-88b4-7e527df3301b",
    "5c95937f-4d77-4982-95e1-f11f45250007",
    "85c6c0bd-5ebe-441b-9d08-a4391ac5e402",
    "a9962a2d-b1aa-4e58-b57a-8ad94db12cda",
    "14769e0f-d7d7-483d-a1e0-89766b3c2d2a",
    "afc502a2-403f-42b7-ba5a-2a166904a437",
    "2d3d0a18-51eb-4a3f-a17f-b5c5d5d4e375",
    "e14def05-7890-4135-b448-fc4297451557",
    "797bb3d9-c402-4450-bc77-b438131c7533",
    "2c284b9e-d285-48f4-bc26-1661a7875f3e",
    "997963ef-545d-41d3-9851-9efffec3ffa6",
    "4ac2a3cc-88b7-4048-83bb-a5576edb18fe",
    "5a07d780-41ba-40a7-bf41-ac103a584524",
    "25a3fb97-ae21-47e5-937e-8d91f9b23bee",
    "7b415fe3-4220-45cc-a09d-3f2328debaae",
    "1520100a-dd0b-43fb-84f5-19e42cb28a0c",
    "5b721e62-b37f-40b7-ae77-2b8e41a62728",
    "b67f5419-462c-4e70-a685-6ad82be9b868",
    "c6d10ffa-ebb7-4501-b8aa-e08cd77e8c6a",
    "968dea3f-0c4a-4fab-92bd-a8f3a729b111",
    "9004829d-8e5a-45c0-bf19-7f536ce03685",
    "a08f9ad5-3f6f-4842-8548-944f35daed04",
    "e27103ad-375d-4e26-9461-f5ea28215264",
    "ab68f241-26d3-4a66-8985-f91fdce5f0b9",
    "ff68dcc4-9909-4744-ac8e-cb2f0787eaac",
    "c8fbcbf2-b30f-4c60-ad8b-a2c62420cb8d",
    "61f935f7-015a-4c9b-8753-97dafe7fe081",
    "6fb7ef5a-b7be-4136-998f-8c86f9a71286",
    "d2e2d7a4-cc23-4fd1-967c-369cdf2ccae0",
    "a7745019-38f0-4198-8f44-4c4293037107",
    "04801f2b-6b8e-499d-b6bb-9ee7031b13d3",
    "12f51b2d-faad-434d-97f6-5b34cd141c76",
]

FIXED_HOLDOUT_EXECUTION_IDS = {
    "7788d2f7-1b44-4410-998b-e7fa087f85c7",  # General
    "bbc70da4-45ad-40f0-88b4-7e527df3301b",  # Sample
}

FEATURES_BY_MODE = {
    "General": ["document_count", "document_mib", "procedure_count_used"],
    "Sample": [
        "document_count",
        "document_mib",
        "sample_count",
        "procedure_count_used",
    ],
}


def batched(values: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [jsonable(item) for item in value]
    return value


class MetabaseMCP:
    """Minimal read-only client for the configured Metabase MCP server."""

    def __init__(self) -> None:
        credential = json.loads(
            subprocess.check_output(
                [
                    "security",
                    "find-generic-password",
                    "-s",
                    "Codex MCP Credentials",
                    "-a",
                    "metabase|8758069aa2045dff",
                    "-w",
                ],
                text=True,
            )
        )
        self.url = credential["url"]
        self.session = requests.Session()
        self.headers = {
            "Authorization": "Bearer " + credential["token_response"]["access_token"],
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        response = self.session.post(
            self.url,
            headers=self.headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "testing-agent-cost", "version": "1"},
                },
            },
            timeout=30,
        )
        response.raise_for_status()
        self.headers["mcp-session-id"] = response.headers["mcp-session-id"]
        self.session.post(
            self.url,
            headers=self.headers,
            json={
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            },
            timeout=30,
        ).raise_for_status()

    @staticmethod
    def _event_json(response: requests.Response) -> dict[str, Any]:
        events = [
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        if not events:
            raise RuntimeError("Metabase MCP returned no JSON event")
        return events[-1]

    def execute(self, sql: str) -> tuple[list[str], list[list[Any]]]:
        response = self.session.post(
            self.url,
            headers=self.headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "execute_sql",
                    "arguments": {"database_id": DATABASE_ID, "sql": sql},
                },
            },
            timeout=240,
        )
        response.raise_for_status()
        payload = self._event_json(response)
        result = payload["result"]
        if result.get("isError"):
            raise RuntimeError(result["content"][0]["text"])
        text = next(item["text"] for item in result["content"] if item["type"] == "text")
        query_result = json.loads(text)
        if query_result["status"] != "completed":
            raise RuntimeError(text)
        columns = [column["name"] for column in query_result["data"]["cols"]]
        return columns, query_result["data"]["rows"]


def feature_sql() -> str:
    ids = ",".join(f"'{value}'::uuid" for value in CALIBRATION_EXECUTION_IDS)
    return rf"""
WITH ranked AS (
  SELECT x.*, p.title AS agent_name,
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
), selected AS (
  SELECT r.*,
         CASE WHEN r.id IN ({ids}) THEN 'calibration'
              ELSE 'july30_backfill' END AS source_scope
  FROM ranked r
  JOIN engagements e ON e.id = r.engagement_id AND e.deleted_at IS NULL
  JOIN companies c ON c.id = e.firm_owner_company_id AND c.deleted_at IS NULL
  WHERE r.id IN ({ids})
     OR (
       r.latest_rank = 1
       AND r.completed_at >= TIMESTAMPTZ '{START_AT}'
       AND c.name NOT ILIKE '%demo%'
       AND c.name NOT ILIKE '%test%'
       AND c.name NOT ILIKE '%Baker Tilly%'
       AND c.name NOT ILIKE '%Protiviti%'
       AND (
         (CASE WHEN r.agent_name ~* '(^|[^A-Z0-9])SOC([^A-Z0-9]|$)' THEN 1 ELSE 0 END)
       + (CASE WHEN r.agent_name ~* '(^|[^A-Z0-9])PCI([^A-Z0-9]|$)' THEN 1 ELSE 0 END)
       + (CASE WHEN r.agent_name ~* '(^|[^A-Z0-9])HITRUST([^A-Z0-9]|$)' THEN 1 ELSE 0 END)
       + (CASE WHEN r.agent_name ~* '(^|[^A-Z0-9])SOX([^A-Z0-9]|$)' THEN 1 ELSE 0 END)
       ) = 1
     )
), inherit_mapping_flag AS (
  SELECT id
  FROM feature_flags
  WHERE name = 'ai-inherit-sample-mapping' AND deleted_at IS NULL
  LIMIT 1
), inherit_mapping_flag_events AS (
  SELECT l.target_type, l.target_id, l.action, l.created_at
  FROM feature_flag_audit_logs l
  JOIN inherit_mapping_flag ff ON ff.id = l.feature_flag_id
  WHERE l.target_type IN ('company', 'engagement')
  UNION ALL
  SELECT 'company', cf.company_id, 'enabled', cf.created_at
  FROM company_feature_flags cf
  JOIN inherit_mapping_flag ff ON ff.id = cf.feature_flag_id
  UNION ALL
  SELECT 'engagement', ef.engagement_id, 'enabled', ef.created_at
  FROM engagement_feature_flags ef
  JOIN inherit_mapping_flag ff ON ff.id = ef.feature_flag_id
), step_features AS (
  SELECT s.ai_pipeline_execution_id,
         BOOL_OR(ps.endpoint ILIKE '%populationTesting%') AS has_sample,
         BOOL_OR(ps.endpoint ILIKE '%generalTesting%') AS has_general,
         (ARRAY_AGG(s.created_at ORDER BY ps.sequence_id, s.created_at)
            FILTER (WHERE ps.endpoint ILIKE '%populationTestingIdentifyEvidence%'))[1]
            AS sample_identify_step_created_at,
         (ARRAY_AGG(s.output ORDER BY ps.sequence_id, s.created_at)
            FILTER (WHERE ps.endpoint = 'setExecutionContext'))[1] AS context_output,
         (ARRAY_AGG(COALESCE(s.output->>'population_items_table_id',
                            s.input->>'population_items_table_id')
                    ORDER BY ps.sequence_id, s.created_at)
            FILTER (WHERE COALESCE(s.output->>'population_items_table_id',
                                   s.input->>'population_items_table_id') IS NOT NULL))[1]
            AS population_items_table_id,
         JSONB_AGG(
           JSONB_BUILD_OBJECT(
             'step_id', s.id,
             'endpoint', ps.endpoint,
             'langsmith_run_id', s.langsmith_run_id,
             'sequence', ps.sequence_id
           ) ORDER BY ps.sequence_id, s.created_at
         ) AS steps
  FROM ai_pipeline_execution_steps s
  JOIN ai_pipeline_steps ps ON ps.id = s.ai_pipeline_step_id
  JOIN selected x ON x.id = s.ai_pipeline_execution_id
  WHERE s.deleted_at IS NULL AND ps.deleted_at IS NULL
  GROUP BY s.ai_pipeline_execution_id
)
SELECT
  x.id::text AS execution_id,
  x.langsmith_thread_id,
  x.completed_at,
  x.group_id::text AS execution_group_id,
  x.workplan_row_id::text AS workplan_row_id,
  x.source_scope,
  c.name AS firm_name,
  client.name AS client_company_name,
  e.id AS engagement_id,
  e.name AS engagement_name,
  template_engagement.name AS engagement_template_name,
  w.id AS workplan_id,
  w.name AS workplan_name,
  wt.id::text AS workplan_template_id,
  wt.name AS workplan_template_name,
  f.title AS framework_name,
  control_key.user_defined_key AS control_key,
  x.agent_name,
  (COALESCE(company_inherit_flag.enabled, FALSE)
    OR COALESCE(engagement_inherit_flag.enabled, FALSE))
    AS ai_inherit_sample_mapping_enabled,
  CASE WHEN sf.has_sample THEN 'Sample'
       WHEN sf.has_general THEN 'General' END AS mode,
  CASE WHEN x.agent_name ~* '(^|[^A-Z0-9])SOC([^A-Z0-9]|$)' THEN 'SOC'
       WHEN x.agent_name ~* '(^|[^A-Z0-9])PCI([^A-Z0-9]|$)' THEN 'PCI'
       WHEN x.agent_name ~* '(^|[^A-Z0-9])HITRUST([^A-Z0-9]|$)' THEN 'HITRUST'
       WHEN x.agent_name ~* '(^|[^A-Z0-9])SOX([^A-Z0-9]|$)' THEN 'SOX'
       ELSE NULL END AS model_service_line,
  sf.context_output->'file_revision_ids' AS file_revision_ids,
  sf.population_items_table_id,
  pc.id::text AS procedure_column_id,
  pc.title AS procedure_column_title,
  sf.context_output #>> '{{trigger_context_snapshot,column_selectors,testing_procedure_column_id,value}}'
    AS procedure_raw,
  sf.steps
FROM selected x
JOIN step_features sf ON sf.ai_pipeline_execution_id = x.id
JOIN engagements e ON e.id = x.engagement_id AND e.deleted_at IS NULL
JOIN companies c ON c.id = e.firm_owner_company_id AND c.deleted_at IS NULL
LEFT JOIN companies client ON client.id = e.company_id
LEFT JOIN engagements template_engagement ON template_engagement.id = e.template_engagement_id
LEFT JOIN workplan_rows wr ON wr.id = x.workplan_row_id
LEFT JOIN workplans w ON w.id = wr.workplan_id
LEFT JOIN workplan_templates wt ON wt.id = w.template_id
LEFT JOIN frameworks f ON f.id = e.primary_framework_id
LEFT JOIN workplan_columns pc
  ON pc.id = NULLIF(sf.context_output->>'testing_procedure_column_id', '')::uuid
LEFT JOIN LATERAL (
  SELECT COALESCE(
    (
      SELECT event.action = 'enabled'
      FROM inherit_mapping_flag_events event
      WHERE event.target_type = 'company'
        AND event.target_id = e.firm_owner_company_id
        AND event.created_at <= COALESCE(sf.sample_identify_step_created_at, x.created_at)
      ORDER BY event.created_at DESC
      LIMIT 1
    ),
    (
      SELECT event.action = 'disabled'
      FROM inherit_mapping_flag_events event
      WHERE event.target_type = 'company'
        AND event.target_id = e.firm_owner_company_id
        AND event.created_at > COALESCE(sf.sample_identify_step_created_at, x.created_at)
      ORDER BY event.created_at ASC
      LIMIT 1
    ),
    FALSE
  ) AS enabled
) company_inherit_flag ON TRUE
LEFT JOIN LATERAL (
  SELECT COALESCE(
    (
      SELECT event.action = 'enabled'
      FROM inherit_mapping_flag_events event
      WHERE event.target_type = 'engagement'
        AND event.target_id = e.id
        AND event.created_at <= COALESCE(sf.sample_identify_step_created_at, x.created_at)
      ORDER BY event.created_at DESC
      LIMIT 1
    ),
    (
      SELECT event.action = 'disabled'
      FROM inherit_mapping_flag_events event
      WHERE event.target_type = 'engagement'
        AND event.target_id = e.id
        AND event.created_at > COALESCE(sf.sample_identify_step_created_at, x.created_at)
      ORDER BY event.created_at ASC
      LIMIT 1
    ),
    FALSE
  ) AS enabled
) engagement_inherit_flag ON TRUE
LEFT JOIN LATERAL (
  SELECT wsr.user_defined_key
  FROM workplan_section_rows wsr
  WHERE wsr.workplan_row_id = x.workplan_row_id AND wsr.hidden_at IS NULL
  ORDER BY wsr.updated_at DESC, wsr.created_at DESC
  LIMIT 1
) control_key ON TRUE
WHERE (sf.has_sample OR sf.has_general)
ORDER BY x.completed_at, x.id
"""


def service_variant(agent_name: str) -> str:
    matches = []
    for label, pattern in (
        ("ROC", r"(^|[^A-Z0-9])ROC([^A-Z0-9]|$)"),
        ("SAQ", r"(^|[^A-Z0-9])SAQ([^A-Z0-9]|$)"),
        ("P+P", r"(^|[^A-Z0-9])P\+P([^A-Z0-9]|$)"),
        ("Implemented", r"implemented|implementation"),
    ):
        if re.search(pattern, agent_name or "", flags=re.IGNORECASE):
            matches.append(label)
    return "+".join(matches)


def expected_procedure_title(service_line: str, variant: str) -> str | None:
    if service_line != "HITRUST":
        return "Agent Test Procedures"
    if "P+P" in variant:
        return "P+P Agent Test Procedures"
    if "Implemented" in variant:
        return "Implemented Agent Test Procedures"
    return None


def count_procedures(raw: Any) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return len(parsed) or None
    except (TypeError, json.JSONDecodeError):
        pass
    numbered = len(re.findall(r"(?m)^\s*(?:[A-Z]|\d+)\s*[.)]\s+", text))
    bullets = len(re.findall(r"(?m)^\s*[-*•]\s+", text))
    if max(numbered, bullets) >= 1:
        return max(numbered, bullets)
    blocks = [block for block in re.split(r"\n\s*\n", text) if block.strip()]
    return len(blocks) if len(blocks) >= 2 else 1


def normalize_feature_rows(columns: list[str], values: list[list[Any]]) -> list[dict[str, Any]]:
    rows = []
    for raw_row in values:
        row = dict(zip(columns, raw_row))
        if isinstance(row["steps"], str):
            row["steps"] = json.loads(row["steps"])
        if isinstance(row["file_revision_ids"], str):
            row["file_revision_ids"] = json.loads(row["file_revision_ids"])
        row["file_revision_ids"] = row["file_revision_ids"] or []
        row["agent_variant"] = service_variant(row["agent_name"] or "")
        expected = expected_procedure_title(
            row["model_service_line"] or "", row["agent_variant"]
        )
        row["expected_procedure_column_title"] = expected
        exact_column = expected is not None and row["procedure_column_title"] == expected
        row["observed_procedure_count"] = (
            count_procedures(row["procedure_raw"]) if exact_column else None
        )
        if row["model_service_line"] == "HITRUST" and expected is None:
            row["procedure_contract_status"] = "unknown_hitrust_variant"
        elif not exact_column:
            row["procedure_contract_status"] = "exact_column_missing_or_not_selected"
        elif row["observed_procedure_count"] is None:
            row["procedure_contract_status"] = "exact_column_blank"
        else:
            row["procedure_contract_status"] = "observed"
        flag_enabled = bool(row.get("ai_inherit_sample_mapping_enabled"))
        row["ai_inherit_sample_mapping_enabled"] = flag_enabled
        if row["mode"] != "Sample":
            row["sample_mapping_filter_status"] = "not_applicable_general"
        elif flag_enabled:
            row["sample_mapping_filter_status"] = "excluded_flag_active"
        else:
            row["sample_mapping_filter_status"] = "eligible_flag_off"
        row["page_count"] = None
        row["engagement_link"] = (
            f"https://app.fieldguide.io/engagements/{row['engagement_id']}"
            f"/workplan/{row['workplan_id']}"
        )
        rows.append(row)
    return rows


def hydrate_document_and_sample_counts(
    metabase: MetabaseMCP, rows: list[dict[str, Any]]
) -> None:
    revision_ids = sorted(
        {str(revision_id) for row in rows for revision_id in row["file_revision_ids"]}
    )
    revision_sizes: dict[str, float | None] = {}
    for number, chunk in enumerate(batched(revision_ids, 400), start=1):
        ids = ",".join(f"'{value}'::uuid" for value in chunk)
        columns, values = metabase.execute(
            f"""
SELECT fr.id::text AS file_revision_id, COALESCE(fr.size, fo.size) AS size_bytes
FROM file_revisions fr
LEFT JOIN file_objects fo ON fo.id = fr.file_object_id
WHERE fr.id IN ({ids})
"""
        )
        for value_row in values:
            record = dict(zip(columns, value_row))
            revision_sizes[record["file_revision_id"]] = (
                float(record["size_bytes"]) if record["size_bytes"] is not None else None
            )
        print(f"document-size batches: {number}")

    table_ids = sorted(
        {
            str(row["population_items_table_id"])
            for row in rows
            if row["population_items_table_id"]
        }
    )
    sample_counts: dict[str, int] = {}
    for number, chunk in enumerate(batched(table_ids, 400), start=1):
        ids = ",".join(f"'{value}'::uuid" for value in chunk)
        columns, values = metabase.execute(
            f"""
SELECT mr.ai_message_table_id::text AS table_id, COUNT(*) AS sample_count
FROM ai_message_table_rows mr
WHERE mr.deleted_at IS NULL AND mr.ai_message_table_id IN ({ids})
GROUP BY mr.ai_message_table_id
"""
        )
        for value_row in values:
            record = dict(zip(columns, value_row))
            sample_counts[record["table_id"]] = int(record["sample_count"])
        print(f"sample-count batches: {number}")

    for row in rows:
        sizes = [revision_sizes.get(str(value)) for value in row["file_revision_ids"]]
        row["document_count"] = len(row["file_revision_ids"])
        row["unresolved_document_count"] = sum(value is None for value in sizes)
        row["document_size_bytes"] = sum(value or 0 for value in sizes)
        row["document_mib"] = row["document_size_bytes"] / 1048576
        row["sample_count"] = (
            sample_counts.get(str(row["population_items_table_id"]), 0)
            if row["mode"] == "Sample"
            else 0
        )


def load_cache() -> dict[str, Any]:
    if not CACHE_JSON.exists():
        return {"direct": {}, "prompt": {}}
    return json.loads(CACHE_JSON.read_text())


def save_cache(cache: dict[str, Any]) -> None:
    CACHE_JSON.write_text(json.dumps(cache, indent=2, sort_keys=True))


def retry_langsmith(call, label: str):
    for attempt in range(8):
        try:
            return call()
        except Exception as error:  # SDK uses several HTTP exception wrappers.
            if attempt == 7:
                raise
            wait = min(45, 5 * (attempt + 1))
            print(f"{label}: {type(error).__name__}; retrying in {wait}s")
            time.sleep(wait)


def run_record(run: Any) -> dict[str, Any]:
    metadata = (run.extra or {}).get("metadata", {})
    return {
        "id": str(run.id),
        "name": run.name,
        "total_cost": float(run.total_cost or 0),
        "session_id": str(run.session_id) if run.session_id else None,
        "start_time": run.start_time.isoformat() if run.start_time else None,
        "temporal_workflow_id": metadata.get("temporal_workflow_id"),
        "thread_id": metadata.get("thread_id"),
        "thread_metadata_checked": True,
        "status": run.status,
        "error": bool(run.error),
    }


def successful_root(record: dict[str, Any] | None) -> bool:
    return bool(
        record
        and record.get("status") == "success"
        and not record.get("error", False)
    )


def refresh_direct_records(run_ids: Iterable[str], cache: dict[str, Any]) -> None:
    client = Client()
    ids = sorted(
        set(run_ids)
        - {
            run_id
            for run_id, record in cache["direct"].items()
            if successful_root(record) and record.get("thread_metadata_checked")
        }
    )
    for number, chunk in enumerate(batched(ids, 100), start=1):
        found = retry_langsmith(
            lambda: list(
                client.list_runs(
                    run_ids=chunk,
                    select=[
                        "id",
                        "name",
                        "total_cost",
                        "session_id",
                        "start_time",
                        "extra",
                        "status",
                        "error",
                    ],
                )
            ),
            f"direct batch {number}",
        )
        for run in found:
            cache["direct"][str(run.id)] = run_record(run)
        save_cache(cache)
        print(f"direct roots: {min(number * 100, len(ids))}/{len(ids)} queried")


def refresh_direct_costs(rows: list[dict[str, Any]], cache: dict[str, Any]) -> None:
    refresh_direct_records(
        {
            str(step["langsmith_run_id"])
            for row in rows
            for step in row["steps"]
            if step.get("endpoint") != "runAIPrompt" and step.get("langsmith_run_id")
        },
        cache,
    )


def refresh_direct_metadata_from_csv(
    rows: list[dict[str, Any]], cache: dict[str, Any]
) -> None:
    refresh_direct_records(
        {
            run_id
            for row in rows
            for run_id in str(row.get("direct_trace_ids") or "").split(";")
            if run_id and run_id != "nan"
        },
        cache,
    )


def expected_prompt_workflows(row: dict[str, Any], step_id: str) -> list[str]:
    return [
        f"RunTestingAgentByTrigger-{row['workplan_row_id']}-{step_id}-runAIPrompt",
        f"run-composable-agent-single-step-{step_id}-{step_id}-runAIPrompt",
        f"run-composable-agent-{row['execution_group_id']}-{step_id}-runAIPrompt",
    ]


def refresh_prompt_costs(rows: list[dict[str, Any]], cache: dict[str, Any]) -> None:
    client = Client()
    pending = []
    for row in rows:
        prompt_steps = [step for step in row["steps"] if step.get("endpoint") == "runAIPrompt"]
        if len(prompt_steps) != 1:
            continue
        step_id = str(prompt_steps[0]["step_id"])
        cached_matches = cache["prompt"].get(step_id, [])
        if len(cached_matches) != 1 or not successful_root(cached_matches[0]):
            pending.append((row, step_id))

    # Two-day completion buckets let each search use a <= 7-day API window.
    buckets: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
    for row, step_id in pending:
        completed = pd.to_datetime(row["completed_at"], utc=True).to_pydatetime()
        ordinal = completed.date().toordinal()
        bucket_start = datetime.fromordinal(ordinal - ordinal % 2).replace(tzinfo=timezone.utc)
        buckets[bucket_start.isoformat()].append((row, step_id))

    total_chunks = sum((len(items) + 19) // 20 for items in buckets.values())
    done = 0
    for bucket_key, items in sorted(buckets.items()):
        bucket_start = datetime.fromisoformat(bucket_key)
        window_start = bucket_start - timedelta(days=2)
        window_end = bucket_start + timedelta(days=4)
        for item_chunk in [items[i : i + 20] for i in range(0, len(items), 20)]:
            workflows = [
                workflow
                for row, step_id in item_chunk
                for workflow in expected_prompt_workflows(row, step_id)
            ]
            workflow_filter = (
                'and(eq(metadata_key,"temporal_workflow_id"),'
                f'in(metadata_value,{json.dumps(workflows, separators=(",", ":"))}))'
            )
            found = retry_langsmith(
                lambda: list(
                    client.list_runs(
                        project_name="ai-prompts",
                        is_root=True,
                        start_time=window_start,
                        end_time=window_end,
                        filter=workflow_filter,
                        select=[
                            "id",
                            "name",
                            "total_cost",
                            "session_id",
                            "start_time",
                            "extra",
                            "status",
                            "error",
                        ],
                    )
                ),
                f"prompt batch {done + 1}",
            )
            by_workflow: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for run in found:
                record = run_record(run)
                if record["temporal_workflow_id"]:
                    by_workflow[record["temporal_workflow_id"]].append(record)
            for row, step_id in item_chunk:
                matches = []
                for workflow in expected_prompt_workflows(row, step_id):
                    matches.extend(by_workflow.get(workflow, []))
                cache["prompt"][step_id] = matches
            save_cache(cache)
            done += 1
            print(f"Run AI Prompt roots: {done}/{total_chunks} batches queried")
            time.sleep(1.1)  # Structured short-window queries allow 10 calls/10s.


def trace_url(record: dict[str, Any] | None) -> str | None:
    if not record or not record.get("session_id"):
        return None
    return (
        f"https://smith.langchain.com/o/{LANGSMITH_ORG_ID}/projects/p/"
        f"{record['session_id']}/r/{record['id']}?poll=true"
    )


def thread_url(project_id: str | None, thread_id: str | None) -> str | None:
    if not project_id or not thread_id:
        return None
    return (
        f"https://smith.langchain.com/o/{LANGSMITH_ORG_ID}/projects/p/"
        f"{project_id}/t/{thread_id}"
    )


def attach_langsmith_links(
    row: dict[str, Any],
    direct_records: list[dict[str, Any] | None],
    prompt_matches: list[dict[str, Any]],
) -> None:
    resolved_direct = [record for record in direct_records if record]
    project_ids = {
        str(record["session_id"])
        for record in resolved_direct
        if record.get("session_id")
    }
    observed_thread_ids = {
        str(record["thread_id"])
        for record in resolved_direct
        if record.get("thread_id")
    }
    stored_thread_id = row.get("langsmith_thread_id")
    if stored_thread_id and str(stored_thread_id) != "nan":
        observed_thread_ids.add(str(stored_thread_id))

    thread_id = next(iter(observed_thread_ids)) if len(observed_thread_ids) == 1 else None
    project_id = next(iter(project_ids)) if len(project_ids) == 1 else None
    row["langsmith_thread_id"] = thread_id
    row["main_langsmith_thread_url"] = thread_url(project_id, thread_id)
    row["run_ai_prompt_trace_url"] = (
        trace_url(prompt_matches[0]) if len(prompt_matches) == 1 else None
    )


def attach_costs(rows: list[dict[str, Any]], cache: dict[str, Any]) -> None:
    for row in rows:
        direct_steps = [step for step in row["steps"] if step.get("endpoint") != "runAIPrompt"]
        direct_ids = [str(step["langsmith_run_id"]) for step in direct_steps if step.get("langsmith_run_id")]
        direct_records = [cache["direct"].get(run_id) for run_id in direct_ids]
        prompt_steps = [step for step in row["steps"] if step.get("endpoint") == "runAIPrompt"]
        prompt_matches = (
            cache["prompt"].get(str(prompt_steps[0]["step_id"]), [])
            if len(prompt_steps) == 1
            else []
        )
        row["expected_direct_root_count"] = len(direct_ids)
        row["resolved_direct_root_count"] = sum(record is not None for record in direct_records)
        row["expected_run_ai_prompt_root_count"] = len(prompt_steps)
        row["resolved_run_ai_prompt_root_count"] = len(prompt_matches)
        complete = (
            len(direct_ids) == len(direct_steps)
            and all(record is not None for record in direct_records)
            and len(prompt_steps) <= 1
            and len(prompt_matches) == len(prompt_steps)
        )
        row["cost_attribution_status"] = "complete" if complete else "incomplete"
        row["actual_cost"] = (
            sum(record["total_cost"] for record in direct_records if record)
            + sum(record["total_cost"] for record in prompt_matches)
            if complete
            else None
        )
        cost_bearing = [record for record in direct_records if record]
        cost_bearing.extend(prompt_matches)
        root_statuses = [
            str(record.get("status") or "unknown") for record in cost_bearing
        ]
        row["root_status_summary"] = ";".join(sorted(Counter(root_statuses).elements()))
        row["all_roots_success"] = bool(
            complete and cost_bearing and all(successful_root(record) for record in cost_bearing)
        )
        if not complete:
            row["root_eligibility_status"] = "incomplete_cost_attribution"
        elif row["all_roots_success"]:
            row["root_eligibility_status"] = "eligible"
        elif "unknown" in root_statuses:
            row["root_eligibility_status"] = "unknown_root_status"
        else:
            row["root_eligibility_status"] = "non_success_root"
        attach_langsmith_links(row, direct_records, prompt_matches)
        row["direct_trace_ids"] = ";".join(
            record["id"] for record in direct_records if record
        )
        row["run_ai_prompt_trace_id"] = (
            prompt_matches[0]["id"] if len(prompt_matches) == 1 else None
        )


def attach_cached_root_statuses(
    rows: list[dict[str, Any]], cache: dict[str, Any]
) -> None:
    """Refresh root eligibility on an existing CSV without re-querying Metabase."""
    prompt_by_id = {
        record["id"]: record
        for matches in cache["prompt"].values()
        for record in matches
    }
    for row in rows:
        direct_ids = [
            value
            for value in str(row.get("direct_trace_ids") or "").split(";")
            if value and value != "nan"
        ]
        direct_records = [cache["direct"].get(run_id) for run_id in direct_ids]
        prompt_id = row.get("run_ai_prompt_trace_id")
        prompt_records = []
        if prompt_id and str(prompt_id) != "nan":
            prompt_record = prompt_by_id.get(str(prompt_id))
            if prompt_record:
                prompt_records.append(prompt_record)
        records = direct_records + prompt_records
        statuses = [
            str(record.get("status") or "unknown")
            for record in records
            if record
        ]
        complete = row.get("cost_attribution_status") == "complete"
        row["root_status_summary"] = ";".join(sorted(Counter(statuses).elements()))
        row["all_roots_success"] = bool(
            complete
            and records
            and all(successful_root(record) for record in records)
        )
        if not complete:
            row["root_eligibility_status"] = "incomplete_cost_attribution"
        elif row["all_roots_success"]:
            row["root_eligibility_status"] = "eligible"
        elif "unknown" in statuses or any(record is None for record in records):
            row["root_eligibility_status"] = "unknown_root_status"
        else:
            row["root_eligibility_status"] = "non_success_root"
        attach_langsmith_links(row, direct_records, prompt_records)
        row.setdefault("unresolved_document_count", 0)


def average_lookup(observed: pd.DataFrame) -> dict[str, Any]:
    observed = observed[observed["observed_procedure_count"].notna()].copy()
    rules = {}
    for keys, label in (
        (["agent_name", "workplan_template_id", "mode"], "agent_template_average"),
        (["model_service_line", "mode"], "service_line_average"),
        (["mode"], "mode_average"),
    ):
        stats = (
            observed.groupby(keys, dropna=False)["observed_procedure_count"]
            .agg(["mean", "count"])
            .reset_index()
        )
        rules[label] = (keys, stats)
    return rules


def impute_procedures(reference: pd.DataFrame, target: pd.DataFrame) -> pd.DataFrame:
    result = target.copy()
    result["procedure_count_used"] = result["observed_procedure_count"]
    result["procedure_count_source"] = np.where(
        result["observed_procedure_count"].notna(), "observed", None
    )
    result["procedure_average_group_size"] = np.where(
        result["observed_procedure_count"].notna(), 1, np.nan
    )
    rules = average_lookup(reference)
    for index, row in result[result["procedure_count_used"].isna()].iterrows():
        for label in ("agent_template_average", "service_line_average", "mode_average"):
            keys, stats = rules[label]
            matches = stats
            for key in keys:
                if pd.isna(row[key]):
                    matches = matches[matches[key].isna()]
                else:
                    matches = matches[matches[key] == row[key]]
            if matches.empty:
                continue
            stat = matches.iloc[0]
            if label != "mode_average" and int(stat["count"]) < 5:
                continue
            result.at[index, "procedure_count_used"] = float(stat["mean"])
            result.at[index, "procedure_count_source"] = label
            result.at[index, "procedure_average_group_size"] = int(stat["count"])
            break
    return result


def eligible_frame(
    rows: list[dict[str, Any]], *, exclude_sample_mapping_flag: bool = True
) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    numeric = [
        "document_count",
        "document_mib",
        "sample_count",
        "observed_procedure_count",
        "actual_cost",
        "unresolved_document_count",
    ]
    for column in numeric:
        if column not in frame.columns and column == "unresolved_document_count":
            frame[column] = 0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if "all_roots_success" not in frame.columns:
        frame["all_roots_success"] = False
    frame["all_roots_success"] = frame["all_roots_success"].map(
        lambda value: value is True or str(value).lower() == "true"
    )
    if "ai_inherit_sample_mapping_enabled" not in frame.columns:
        frame["ai_inherit_sample_mapping_enabled"] = False
    frame["ai_inherit_sample_mapping_enabled"] = frame[
        "ai_inherit_sample_mapping_enabled"
    ].map(lambda value: value is True or str(value).lower() == "true")
    eligible = frame[
        frame["mode"].isin(["General", "Sample"])
        & frame["all_roots_success"]
        & frame["actual_cost"].notna()
        & frame["document_count"].notna()
        & frame["document_mib"].notna()
        & (frame["unresolved_document_count"] == 0)
        & ((frame["mode"] != "Sample") | frame["sample_count"].notna())
    ].copy()
    if exclude_sample_mapping_flag:
        eligible = eligible[
            (eligible["mode"] != "Sample")
            | ~eligible["ai_inherit_sample_mapping_enabled"]
        ].copy()
    return eligible


def populate_dataset_imputation(rows: list[dict[str, Any]]) -> None:
    """Add the auditable full-dataset procedure input to every exported row."""
    target = pd.DataFrame(rows)
    target["observed_procedure_count"] = pd.to_numeric(
        target["observed_procedure_count"], errors="coerce"
    )
    reference = eligible_frame(rows)
    filled = impute_procedures(reference, target)
    for index, row in filled.iterrows():
        rows[index]["procedure_count_known"] = bool(
            pd.notna(row["observed_procedure_count"])
        )
        rows[index]["procedure_count_used"] = (
            float(row["procedure_count_used"])
            if pd.notna(row["procedure_count_used"])
            else None
        )
        rows[index]["procedure_count_source"] = row["procedure_count_source"]
        rows[index]["procedure_average_group_size"] = (
            int(row["procedure_average_group_size"])
            if pd.notna(row["procedure_average_group_size"])
            else None
        )


def choose_holdout_engagements(frame: pd.DataFrame, mode: str) -> set[str]:
    observed = frame[
        (frame["mode"] == mode) & frame["observed_procedure_count"].notna()
    ].copy()
    observed["engagement_group"] = observed["engagement_id"].astype(str)
    fixed = set(
        observed.loc[
            observed["execution_id"].isin(FIXED_HOLDOUT_EXECUTION_IDS),
            "engagement_group",
        ]
    )
    groups = observed["engagement_group"].nunique()
    if groups < 2:
        return fixed
    splitter = GroupKFold(n_splits=min(5, groups))
    fallback: set[str] | None = None
    for _, test_indices in splitter.split(
        observed, groups=observed["engagement_group"]
    ):
        test_groups = set(observed.iloc[test_indices]["engagement_group"])
        if fallback is None:
            fallback = test_groups
        if fixed.issubset(test_groups):
            return test_groups
    return fallback or fixed


def fit_ridge(
    train: pd.DataFrame, test: pd.DataFrame, mode: str
) -> tuple[dict[str, Any], np.ndarray]:
    features = FEATURES_BY_MODE[mode]
    X_train = train[features].astype(float).to_numpy()
    y_train = train["actual_cost"].astype(float).to_numpy()
    groups = train["engagement_id"].astype(str).to_numpy()
    splits = min(5, len(set(groups)))
    if splits < 2:
        raise RuntimeError(f"{mode} has fewer than two training engagements")
    search = GridSearchCV(
        make_pipeline(StandardScaler(), Ridge(positive=True, max_iter=100000)),
        {"ridge__alpha": np.logspace(-4, 4, 81)},
        scoring="neg_mean_squared_error",
        cv=GroupKFold(n_splits=splits),
    )
    search.fit(X_train, y_train, groups=groups)
    model = search.best_estimator_
    predictions = model.predict(test[features].astype(float).to_numpy())
    scaler = model.named_steps["standardscaler"]
    ridge = model.named_steps["ridge"]
    coefficients = ridge.coef_ / scaler.scale_
    intercept = ridge.intercept_ - np.dot(scaler.mean_, coefficients)
    return (
        {
            "features": features,
            "intercept": float(intercept),
            "coefficients": {
                name: float(value) for name, value in zip(features, coefficients)
            },
            "ridge_alpha": float(search.best_params_["ridge__alpha"]),
            "training_group_cv_rmse": float(np.sqrt(-search.best_score_)),
            "training_rows": len(train),
            "training_engagements": train["engagement_id"].nunique(),
        },
        predictions,
    )


def metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float | None]:
    absolute_pct = np.abs((actual - predicted) / actual) * 100
    return {
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(np.sqrt(mean_squared_error(actual, predicted))),
        "median_absolute_percentage_error": float(np.median(absolute_pct)),
        "r_squared": float(r2_score(actual, predicted)) if len(actual) >= 2 else None,
    }


def fit_variants(rows: list[dict[str, Any]]) -> dict[str, Any]:
    frame = eligible_frame(rows)
    pre_flag_frame = eligible_frame(rows, exclude_sample_mapping_flag=False)
    audit = pd.DataFrame(rows)
    cost_complete = audit.get("cost_attribution_status", pd.Series(dtype=str)).eq(
        "complete"
    )
    root_success = audit.get("all_roots_success", pd.Series(False, index=audit.index)).map(
        lambda value: value is True or str(value).lower() == "true"
    )
    results: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cost_complete_rows": int(cost_complete.sum()),
        "excluded_non_success_root_rows": int((cost_complete & ~root_success).sum()),
        "excluded_sample_mapping_flag_rows": len(pre_flag_frame) - len(frame),
        "training_eligible_rows": len(frame),
        "observed_procedure_rows": int(frame["observed_procedure_count"].notna().sum()),
        "models": {},
    }
    for mode in ("General", "Sample"):
        holdout_engagements = choose_holdout_engagements(frame, mode)
        mode_rows = frame[frame["mode"] == mode].copy()
        is_test = mode_rows["engagement_id"].astype(str).isin(holdout_engagements)
        base_train = mode_rows[~is_test].copy()
        common_test = mode_rows[is_test & mode_rows["observed_procedure_count"].notna()].copy()
        results["models"][mode] = {
            "holdout_engagement_ids": sorted(holdout_engagements),
            "common_observed_holdout_rows": len(common_test),
        }
        for variant in ("imputed", "observed_only"):
            if variant == "imputed":
                train = impute_procedures(base_train, base_train)
                test = impute_procedures(base_train, common_test)
            else:
                train = base_train[base_train["observed_procedure_count"].notna()].copy()
                train["procedure_count_used"] = train["observed_procedure_count"]
                test = common_test.copy()
                test["procedure_count_used"] = test["observed_procedure_count"]
            train = train[train["procedure_count_used"].notna()].copy()
            test = test[test["procedure_count_used"].notna()].copy()
            model, predictions = fit_ridge(train, test, mode)
            model["common_observed_holdout_rows"] = len(test)
            model["common_observed_holdout_metrics"] = metrics(
                test["actual_cost"].astype(float).to_numpy(), predictions
            )
            results["models"][mode][variant] = model
    return results


CSV_COLUMNS = [
    "execution_id",
    "completed_at",
    "source_scope",
    "firm_name",
    "client_company_name",
    "engagement_id",
    "engagement_name",
    "engagement_link",
    "engagement_template_name",
    "workplan_id",
    "workplan_name",
    "workplan_template_id",
    "workplan_template_name",
    "framework_name",
    "workplan_row_id",
    "control_key",
    "agent_name",
    "model_service_line",
    "agent_variant",
    "mode",
    "ai_inherit_sample_mapping_enabled",
    "sample_mapping_filter_status",
    "document_count",
    "document_mib",
    "unresolved_document_count",
    "sample_count",
    "page_count",
    "procedure_column_title",
    "expected_procedure_column_title",
    "procedure_contract_status",
    "observed_procedure_count",
    "procedure_count_known",
    "procedure_count_used",
    "procedure_count_source",
    "procedure_average_group_size",
    "actual_cost",
    "cost_attribution_status",
    "root_status_summary",
    "all_roots_success",
    "root_eligibility_status",
    "expected_direct_root_count",
    "resolved_direct_root_count",
    "expected_run_ai_prompt_root_count",
    "resolved_run_ai_prompt_root_count",
    "langsmith_thread_id",
    "main_langsmith_thread_url",
    "run_ai_prompt_trace_url",
    "direct_trace_ids",
    "run_ai_prompt_trace_id",
]


def write_csv(rows: list[dict[str, Any]]) -> None:
    with DATA_CSV.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse-cost-cache", action="store_true")
    parser.add_argument("--model-from-csv", action="store_true")
    args = parser.parse_args()

    if args.model_from_csv:
        rows = pd.read_csv(DATA_CSV).replace({np.nan: None}).to_dict("records")
        cache = load_cache()
        refresh_direct_metadata_from_csv(rows, cache)
        attach_cached_root_statuses(rows, cache)
        populate_dataset_imputation(rows)
        write_csv(rows)
        results = fit_variants(rows)
        RESULTS_JSON.write_text(json.dumps(jsonable(results), indent=2, sort_keys=True))
        print(json.dumps(results, indent=2))
        print(f"wrote {RESULTS_JSON}")
        return

    metabase = MetabaseMCP()
    columns, values = metabase.execute(feature_sql())
    rows = normalize_feature_rows(columns, values)
    hydrate_document_and_sample_counts(metabase, rows)
    if len(rows) < len(CALIBRATION_EXECUTION_IDS):
        raise RuntimeError("Metabase feature query returned fewer rows than calibration IDs")
    print(f"Metabase feature rows: {len(rows)}")
    print("modes:", dict(Counter(row["mode"] for row in rows)))
    print(
        "observed procedures:",
        sum(row["observed_procedure_count"] is not None for row in rows),
    )

    cache = load_cache()
    refresh_direct_costs(rows, cache)
    if not args.reuse_cost_cache:
        # Existing successful matches are reused; cached misses are refreshed.
        cache["prompt"] = {
            key: value for key, value in cache["prompt"].items() if value
        }
    refresh_prompt_costs(rows, cache)
    attach_costs(rows, cache)
    populate_dataset_imputation(rows)
    write_csv(rows)
    results = fit_variants(rows)
    RESULTS_JSON.write_text(json.dumps(jsonable(results), indent=2, sort_keys=True))
    print("cost attribution:", dict(Counter(row["cost_attribution_status"] for row in rows)))
    print(json.dumps(results, indent=2))
    print(f"wrote {DATA_CSV}")
    print(f"wrote {RESULTS_JSON}")


if __name__ == "__main__":
    main()
```

</details>
