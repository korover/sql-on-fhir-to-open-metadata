import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml


@dataclass
class ProfileTarget:
    om_service: str
    om_database: str
    om_schema: str
    table_name: str
    table_fqn: str
    source_name: str
    viewdefinition_id: Optional[str] = None


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _build_filter_pattern(values: list[str]) -> dict:
    return {"includes": values, "excludes": []}


def resolve_profile_targets(cfg, view_definitions: list[dict], rest, filter_ids=(), filter_tables=()):
    requested_ids = set(filter_ids or ())
    requested_tables = {table.lower() for table in (filter_tables or ())}
    targets: list[ProfileTarget] = []
    seen_fqns: set[str] = set()

    viewdefinitions_by_id = {vd.get("id"): vd for vd in view_definitions if vd.get("id")}

    for mapping in cfg.mappings:
        for override in mapping.table_overrides:
            vd = viewdefinitions_by_id.get(override.viewdefinition_id)
            if not vd:
                continue

            table_name = override.om_table
            table_fqn = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"
            if requested_ids and override.viewdefinition_id not in requested_ids:
                continue
            if requested_tables and table_name.lower() not in requested_tables:
                continue
            if table_fqn in seen_fqns:
                continue

            targets.append(
                ProfileTarget(
                    om_service=mapping.om_service,
                    om_database=mapping.om_database,
                    om_schema=mapping.om_schema,
                    table_name=table_name,
                    table_fqn=table_fqn,
                    source_name=override.viewdefinition_id,
                    viewdefinition_id=override.viewdefinition_id,
                )
            )
            seen_fqns.add(table_fqn)

        for vd in view_definitions:
            vd_id = vd.get("id")
            if requested_ids and vd_id not in requested_ids:
                continue

            table_name = vd.get("name", vd_id or "").lower()
            table_fqn = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"
            if requested_tables and table_name.lower() not in requested_tables:
                continue
            if table_fqn in seen_fqns:
                continue

            if rest.get_table_by_fqn(table_fqn) is None:
                continue

            targets.append(
                ProfileTarget(
                    om_service=mapping.om_service,
                    om_database=mapping.om_database,
                    om_schema=mapping.om_schema,
                    table_name=table_name,
                    table_fqn=table_fqn,
                    source_name=vd_id or table_name,
                    viewdefinition_id=vd_id,
                )
            )
            seen_fqns.add(table_fqn)

    if requested_tables:
        for mapping in cfg.mappings:
            for table_name in requested_tables:
                table_fqn = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"
                if table_fqn in seen_fqns:
                    continue
                if rest.get_table_by_fqn(table_fqn) is None:
                    continue
                targets.append(
                    ProfileTarget(
                        om_service=mapping.om_service,
                        om_database=mapping.om_database,
                        om_schema=mapping.om_schema,
                        table_name=table_name,
                        table_fqn=table_fqn,
                        source_name=table_name,
                    )
                )
                seen_fqns.add(table_fqn)

    if not requested_ids and not requested_tables:
        for mapping in cfg.mappings:
            wildcard_fqn = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.*"
            if wildcard_fqn in seen_fqns:
                continue
            targets.append(
                ProfileTarget(
                    om_service=mapping.om_service,
                    om_database=mapping.om_database,
                    om_schema=mapping.om_schema,
                    table_name="*",
                    table_fqn=wildcard_fqn,
                    source_name=f"{mapping.om_service}-{mapping.om_schema}",
                )
            )
            seen_fqns.add(wildcard_fqn)

    return targets


def write_profiler_configs(cfg, profiling_cfg, jwt_token: str, targets: list[ProfileTarget], output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    grouped_targets: dict[tuple[str, str, str], list[ProfileTarget]] = {}
    for target in targets:
        key = (target.om_service, target.om_database, target.om_schema)
        grouped_targets.setdefault(key, []).append(target)

    generated_files = []
    summary_targets = []

    for _, grouped in grouped_targets.items():
        sample = grouped[0]
        explicit_targets = [target.table_fqn for target in grouped if target.table_name != "*"]
        mapping = next(
            (
                item
                for item in cfg.mappings
                if item.om_service == sample.om_service
                and item.om_database == sample.om_database
                and item.om_schema == sample.om_schema
            ),
            None,
        )
        if mapping is None:
            raise ValueError(
                "No mapping found for profiling workflow "
                f"{sample.om_service}.{sample.om_database}.{sample.om_schema}"
            )

        workflow_name = _normalize_name(
            f"profile-workflow-{sample.om_service}-{sample.om_database}-{sample.om_schema}"
        )
        workflow_path = os.path.join(output_dir, f"{workflow_name}.yaml")

        source_config = {
            "config": {
                "type": "Profiler",
                "includeViews": profiling_cfg.include_views,
                "useFqnForFiltering": profiling_cfg.use_fqn_for_filtering,
                "computeMetrics": profiling_cfg.compute_metrics,
                "computeTableMetrics": profiling_cfg.compute_table_metrics,
                "computeColumnMetrics": profiling_cfg.compute_column_metrics,
                "profileSampleType": profiling_cfg.profile_sample_type,
                "profileSample": profiling_cfg.profile_sample,
                "randomizedSample": profiling_cfg.randomized_sample,
                "threadCount": profiling_cfg.thread_count,
                "timeoutSeconds": profiling_cfg.timeout_seconds,
            },
        }
        if profiling_cfg.use_fqn_for_filtering and explicit_targets:
            source_config["config"]["tableFilterPattern"] = _build_filter_pattern(explicit_targets)
        elif explicit_targets:
            source_config["config"]["tableFilterPattern"] = _build_filter_pattern(
                [target.table_name for target in grouped if target.table_name != "*"]
            )

        workflow = {
            "source": {
                "type": "postgres",
                "serviceName": sample.om_service,
                "serviceConnection": {
                    "config": {
                        "type": "Postgres",
                        "username": mapping.connection_user,
                        "authType": {
                            "password": mapping.connection_password,
                        },
                        "hostPort": f"{mapping.connection_host}:{mapping.connection_port}",
                        "database": mapping.om_database,
                    }
                },
                "sourceConfig": source_config,
            },
            "processor": {
                "type": "orm-profiler",
                "config": {},
            },
            "sink": {"type": "metadata-rest", "config": {}},
            "workflowConfig": {
                "openMetadataServerConfig": {
                    "hostPort": f"{cfg.openmetadata.host}/api",
                    "authProvider": "openmetadata",
                    "securityConfig": {"jwtToken": jwt_token},
                }
            },
        }

        with open(workflow_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(workflow, f, sort_keys=False)
        generated_files.append(workflow_path)

        summary_targets.extend(
            {
                "table_fqn": target.table_fqn,
                "source_name": target.source_name,
                "workflow_file": Path(workflow_path).name,
            }
            for target in grouped
        )

    summary = {
        "workflow_count": len(generated_files),
        "target_count": len([target for target in targets if target.table_name != "*"]),
        "targets": summary_targets,
    }
    summary_path = os.path.join(output_dir, "profile-workflow-summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return generated_files, summary_path, summary


def build_profile_validation_summary(rest, targets: list[ProfileTarget]) -> dict:
    tables = []
    profiled_table_count = 0
    total_profiled_columns = 0
    total_columns = 0

    for target in targets:
        if target.table_name == "*":
            continue

        table = rest.get_table_by_fqn(target.table_fqn)
        latest_profile = rest.get_latest_table_profile(target.table_fqn)
        has_profile = latest_profile is not None
        if has_profile:
            profiled_table_count += 1

        column_count = len(table.get("columns", [])) if table else 0
        profiled_column_count = len(
            [column for column in table.get("columns", []) if column.get("profile")]
        ) if table else 0

        total_columns += column_count
        total_profiled_columns += profiled_column_count

        tables.append(
            {
                "table_fqn": target.table_fqn,
                "has_table_profile": has_profile,
                "profiled_column_count": profiled_column_count,
                "total_column_count": column_count,
                "latest_table_profile": latest_profile,
            }
        )

    return {
        "table_count": len(tables),
        "profiled_table_count": profiled_table_count,
        "profiled_column_count": total_profiled_columns,
        "total_column_count": total_columns,
        "tables": tables,
    }


def write_profile_validation_artifacts(summary: dict, output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    detail_path = os.path.join(output_dir, "profile-validation.json")
    summary_path = os.path.join(output_dir, "profile-validation-summary.json")

    compact_summary = {
        "table_count": summary["table_count"],
        "profiled_table_count": summary["profiled_table_count"],
        "profiled_column_count": summary["profiled_column_count"],
        "total_column_count": summary["total_column_count"],
    }

    with open(detail_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(compact_summary, f, indent=2)

    return detail_path, summary_path, compact_summary
