"""Helpers for assembling the testing-agent spend training table."""

import json
import re

import pandas as pd

_LANGSMITH_WINDOW_START = "2026-06-30 00:00:00+00"
_LANGSMITH_WINDOW_END = "2026-07-29 00:00:00+00"
_COST_TOKEN_COLS = [
    "total_cost",
    "prompt_cost",
    "completion_cost",
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
]


def _thread_summary(
    con,
    window_start=_LANGSMITH_WINDOW_START,
    window_end=_LANGSMITH_WINDOW_END,
):
    """One row per LangSmith thread: cost/token sums and completeness flags.

    Empty llm/tool set -> cost 0. Any error/pending llm/tool row -> cost None.
    All llm/tool success -> real sum. Does not drop incomplete threads.
    """
    thread_summary = con.sql(f"""
        WITH trace_thread_map AS (
            SELECT
                trace_id,
                any_value(json_extract_string(extra, '$.metadata.thread_id')) AS thread_id
            FROM runs
            WHERE json_extract_string(extra, '$.metadata.thread_id') IS NOT NULL
            GROUP BY trace_id
        )
        SELECT
            m.thread_id,
            any_value(r.session_id) AS session_id,
            min(r.start_time) AS thread_start_time,
            max(r.end_time) AS thread_end_time,
            sum(r.total_cost) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS total_cost_raw,
            sum(r.prompt_cost) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS prompt_cost_raw,
            sum(r.completion_cost) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS completion_cost_raw,
            sum(r.total_tokens) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS total_tokens_raw,
            sum(r.prompt_tokens) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS prompt_tokens_raw,
            sum(r.completion_tokens) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS completion_tokens_raw,
            count(*) FILTER (WHERE r.run_type IN ('llm', 'tool') AND r.status = 'success') AS n_cost_bearing_success,
            count(*) FILTER (WHERE r.run_type IN ('llm', 'tool') AND r.status = 'error') AS n_cost_bearing_error,
            count(*) FILTER (WHERE r.run_type IN ('llm', 'tool') AND r.status = 'pending') AS n_cost_bearing_pending,
            count(*) FILTER (WHERE r.run_type IN ('llm', 'tool')) AS n_cost_bearing_rows,
            count(*) FILTER (WHERE r.run_type = 'llm') AS n_llm_calls,
            count(*) FILTER (WHERE r.run_type = 'tool') AS n_tool_calls,
            count(*) FILTER (WHERE r.run_type = 'chain') AS n_chain_steps,
            count(DISTINCT r.trace_id) AS n_traces,
            count(*) AS n_rows
        FROM runs r
        JOIN trace_thread_map m ON m.trace_id = r.trace_id
        GROUP BY m.thread_id
        HAVING min(r.start_time) >= TIMESTAMPTZ '{window_start}'
           AND min(r.start_time) <  TIMESTAMPTZ '{window_end}'
    """).df()

    thread_summary["all_cost_bearing_success"] = (
        thread_summary["n_cost_bearing_success"] == thread_summary["n_cost_bearing_rows"]
    )
    for col in _COST_TOKEN_COLS:
        raw = thread_summary[f"{col}_raw"]
        value = raw.where(thread_summary["all_cost_bearing_success"])
        value = value.mask(thread_summary["n_cost_bearing_rows"] == 0, 0)
        thread_summary[col] = value
    return thread_summary


def _one_hot_from_endpoint(steps, endpoint_to_label, id_col="execution_id", endpoint_col="endpoint"):
    """One-hot encode a mutually-exclusive set of endpoints per id_col.

    endpoint_to_label maps each qualifying endpoint value to its output column label,
    e.g. {"populationTestingIdentifyEvidence": "POP", "generalTestingIdentifyEvidence": "GEN"}.
    Asserts no id_col ever matches more than one label.

    Every distinct id in `steps` is in the result. ids that never hit a mapped
    endpoint get 0 for every label, and a label with no matches still gets a column.
    """
    labels = list(dict.fromkeys(endpoint_to_label.values()))
    all_ids = steps[[id_col]].drop_duplicates()

    relevant = steps[steps[endpoint_col].isin(endpoint_to_label)]
    labels_per_id = relevant.groupby(id_col)[endpoint_col].apply(
        lambda s: {endpoint_to_label[e] for e in s}
    )
    offenders = labels_per_id[labels_per_id.apply(len) > 1]
    assert offenders.empty, f"{id_col}s matching more than one label: {offenders.to_dict()}"

    category = labels_per_id.apply(lambda s: next(iter(s))) if len(labels_per_id) else pd.Series(dtype="object")
    encoded = (
        pd.get_dummies(pd.Categorical(category, categories=labels))
        .astype(int)
        .set_axis(category.index)
        .reset_index()
    )
    if encoded.columns[0] != id_col:
        encoded = encoded.rename(columns={encoded.columns[0]: id_col})

    encoded = all_ids.merge(encoded, on=id_col, how="left")
    encoded[labels] = encoded[labels].fillna(0).astype(int)
    return encoded


def _determine_v1_or_v2(steps, id_col="execution_id", endpoint_col="endpoint"):
    """One-hot encode v1 vs v2 from AnalyzeEffectiveness usage.

    v1 if any step's endpoint contains "AnalyzeEffectiveness"; v2 otherwise.
    """
    is_v1 = steps.groupby(id_col)[endpoint_col].apply(
        lambda s: s.str.contains("AnalyzeEffectiveness").any()
    )
    category = is_v1.map({True: "V1", False: "V2"})
    return pd.get_dummies(category).astype(int).reset_index()


def _drop_kpmg_executions(steps, id_col="execution_id", endpoint_col="endpoint"):
    """Drop executions touching designAndImplementation* or generalAndPopulationTestingIdentifyEvidence.

    Both are KPMG-specific workflow steps — a separate control-suitability-mapping
    audit flow, and the generalAndPopulationTesting hybrid mode's Identify Evidence
    step, respectively.
    """
    design_and_impl_ids = steps.loc[
        steps[endpoint_col].str.contains("designAndImplementation"), id_col
    ].unique()
    general_and_pop_ids = steps.loc[
        steps[endpoint_col].str.contains("generalAndPopulationTestingIdentifyEvidence"), id_col
    ].unique()
    drop_ids = set(design_and_impl_ids) | set(general_and_pop_ids)
    return steps[~steps[id_col].isin(drop_ids)]


def _set_context_features(steps, id_col="execution_id"):
    """document_count and procedure_raw from the setExecutionContext step."""
    context = steps[steps["endpoint"] == "setExecutionContext"].copy()
    context["file_revision_ids_parsed"] = context["file_revision_ids"].apply(
        lambda v: [] if pd.isna(v) else json.loads(v)
    )
    context["document_count"] = context["file_revision_ids_parsed"].apply(len)
    return (
        context.groupby(id_col)
        .agg(
            document_count=("document_count", "first"),
            procedure_raw=("procedure_raw", "first"),
        )
        .reset_index()
    )


def _population_table(steps, id_col="execution_id"):
    """First non-null population_items_table_id per execution, by sequence_id."""
    return (
        steps[steps["population_items_table_id"].notna()]
        .sort_values("sequence_id")
        .groupby(id_col)["population_items_table_id"]
        .first()
        .reset_index()
    )


def _n_steps_by_execution(steps, id_col="execution_id"):
    return steps.groupby(id_col).size().rename("n_steps").reset_index()


def _null_invisible_cost(df):
    """Null cost/tokens when Postgres shows work past setExecutionContext but LangSmith billed $0."""
    out = df.copy()
    invisible = (out["total_cost"] == 0) & (out["n_steps"] > 1)
    out.loc[invisible, ["total_cost", "total_tokens"]] = None
    return out


_COMPLIANCE_PATTERNS = [
    ("SOC", r"(^|[^A-Z0-9])SOC([^A-Z0-9]|$)"),
    ("PCI", r"(^|[^A-Z0-9])PCI([^A-Z0-9]|$)"),
    ("HITRUST", r"(^|[^A-Z0-9])HITRUST([^A-Z0-9]|$)"),
    ("SOX", r"(^|[^A-Z0-9])SOX([^A-Z0-9]|$)"),
    ("SRA", r"(^|[^A-Z0-9])SRA([^A-Z0-9]|$)"),
    ("FedRAMP", r"(^|[^A-Z0-9])FEDRAMP([^A-Z0-9]|$)"),
]
_COMPLIANCE_LABELS = [label for label, _ in _COMPLIANCE_PATTERNS] + ["N/A Compliance Type"]

_AGENT_VARIANT_PATTERNS = [
    ("ROC", r"(^|[^A-Z0-9])ROC([^A-Z0-9]|$)"),
    ("SAQ", r"(^|[^A-Z0-9])SAQ([^A-Z0-9]|$)"),
    ("P+P", r"(^|[^A-Z0-9])P\+P([^A-Z0-9]|$)"),
    ("Implemented", r"implemented|implementation"),
]
_AGENT_VARIANT_LABELS = [label for label, _ in _AGENT_VARIANT_PATTERNS] + ["N/A Agent Variant"]


def _classify_first_match(name, patterns, default=None):
    if not isinstance(name, str):
        return default
    for label, pattern in patterns:
        if re.search(pattern, name, flags=re.IGNORECASE):
            return label
    return default


def _dummies_for_labels(category, labels, prefix):
    encoded = pd.get_dummies(pd.Categorical(category, categories=labels)).astype(int)
    encoded.index = category.index
    return encoded.add_prefix(prefix)


def _determine_compliance_type(df, name_col="agent_name", fallback_col="engagement_name"):
    """One-hot encode the compliance framework tagged in agent_name (or engagement_name)."""
    category = df[name_col].apply(lambda n: _classify_first_match(n, _COMPLIANCE_PATTERNS))
    fallback = df[fallback_col].apply(lambda n: _classify_first_match(n, _COMPLIANCE_PATTERNS))
    category = category.fillna(fallback).fillna("N/A Compliance Type")
    return _dummies_for_labels(category, _COMPLIANCE_LABELS, "compliance_type_")


def _determine_agent_variant(df, name_col="agent_name"):
    """One-hot encode the ROC/SAQ/P+P/Implemented variant tagged in agent_name."""
    category = df[name_col].apply(
        lambda n: _classify_first_match(n, _AGENT_VARIANT_PATTERNS, default="N/A Agent Variant")
    )
    return _dummies_for_labels(category, _AGENT_VARIANT_LABELS, "agent_variant_")


_BYTES_PER_MIB = 1048576


def _merge_document_size(df, document_size):
    out = df.merge(
        document_size[["execution_id", "document_size_bytes", "unresolved_document_count"]],
        on="execution_id",
        how="left",
    )
    out["document_mib"] = out["document_size_bytes"] / _BYTES_PER_MIB
    return out


def _merge_sample_count(df, sample_count):
    """Left-merge sample_count; non-POP executions get 0, not missing."""
    out = df.merge(
        sample_count[["execution_id", "sample_count"]],
        on="execution_id",
        how="left",
    )
    out["sample_count"] = out["sample_count"].where(out["POP"] == 1, 0)
    return out


def _char_count_by_execution(execution_file_revisions, agent_json_paths, char_counts):
    """Aggregate file-revision-level char counts up to execution level.

    A file_revision contributes 0 (not NaN) to the sum when unresolved, so
    char_count_total stays comparable across executions; unresolved_char_count_document_count
    tracks how many of an execution's documents are missing a count, whether
    because there's no S3 path, the fetch errored, or the fetch just hasn't
    reached it yet (char_counts.csv fills in incrementally as the S3 pull runs).
    """
    # execution_file_revisions has one row per (execution, step, file_revision) — the
    # same file_revision_ids array gets echoed across several steps of an execution,
    # so dedupe to one row per (execution, file_revision) before aggregating.
    resolved = execution_file_revisions.drop_duplicates(
        subset=["execution_id", "file_revision_id"]
    ).merge(
        agent_json_paths[["file_revision_id", "agent_json_path"]],
        on="file_revision_id",
        how="left",
    ).merge(
        char_counts[["file_revision_id", "char_count"]],
        on="file_revision_id",
        how="left",
    )
    resolved["unresolved"] = resolved["char_count"].isna()
    return (
        resolved.groupby("execution_id")
        .agg(
            char_count_total=("char_count", "sum"),
            unresolved_char_count_document_count=("unresolved", "sum"),
        )
        .reset_index()
    )


def _merge_char_count(df, char_count_by_execution):
    return df.merge(char_count_by_execution, on="execution_id", how="left")


def _resolve_flag_enabled(target_type, target_id, ref_time, events):
    """Point-in-time flag state, mirroring Josh's LATERAL join (try again (from Josh).md:514-559).

    Most recent event at-or-before ref_time wins if it's "enabled". Else a later
    "disabled" event implies it was on before that. Otherwise false.
    """
    if pd.isna(target_id):
        return False
    relevant = events[
        (events["target_type"] == target_type) & (events["target_id"] == str(int(target_id)))
    ]
    if relevant.empty:
        return False
    before = relevant[relevant["created_at"] <= ref_time].sort_values("created_at")
    if not before.empty and before.iloc[-1]["action"] == "enabled":
        return True
    after = relevant[relevant["created_at"] > ref_time].sort_values("created_at")
    if not after.empty and after.iloc[0]["action"] == "disabled":
        return True
    return False


def _drop_sample_mapping_flag_active(df, steps, flag_events, engagement_firm_owner):
    """Drop Sample executions where ai-inherit-sample-mapping was on at Identify Evidence.

    Does not keep flag-status columns; remaining POP vs GEN already encodes the split.
    """
    events = flag_events.copy()
    events["created_at"] = pd.to_datetime(events["created_at"], utc=True)
    events["target_id"] = events["target_id"].astype(str)

    pop_steps = steps[steps["endpoint"] == "populationTestingIdentifyEvidence"]
    sample_identify_ts = (
        pop_steps.sort_values(["execution_id", "sequence_id", "step_created_at"])
        .groupby("execution_id")["step_created_at"]
        .first()
        .reset_index()
    )
    sample_identify_ts["step_created_at"] = pd.to_datetime(
        sample_identify_ts["step_created_at"], utc=True
    )

    out = df.merge(sample_identify_ts, on="execution_id", how="left")
    out = out.merge(engagement_firm_owner, on="engagement_id", how="left")

    def _flag_enabled_for_row(row):
        if row["POP"] != 1:
            return False
        return _resolve_flag_enabled(
            "company", row["firm_owner_company_id"], row["step_created_at"], events
        ) or _resolve_flag_enabled(
            "engagement", row["engagement_id"], row["step_created_at"], events
        )

    flag_enabled = out.apply(_flag_enabled_for_row, axis=1)
    return out.loc[~flag_enabled].drop(columns=["step_created_at", "firm_owner_company_id"])

