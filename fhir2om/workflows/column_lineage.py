import json
import os
import re
from typing import Optional


FHIRPATH_FUNCTION_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\((.*)\)$")


def normalize_fhirpath(path: str) -> Optional[str]:
    if not path:
        return None

    normalized = path.strip()
    normalized = normalized.replace(".where(true)", "")
    normalized = normalized.replace(".where(false)", "")
    normalized = normalized.replace(".exists()", "")
    normalized = normalized.replace(".first()", "")
    normalized = normalized.replace(".single()", "")

    match = FHIRPATH_FUNCTION_PATTERN.match(normalized)
    if match:
        inner = match.group(1).strip()
        return inner or None

    return normalized or None


def get_virtual_columns_for_viewdefinitions(view_definitions: list[dict]) -> dict[str, list[dict]]:
    virtual_columns_by_resource: dict[str, dict[str, dict]] = {}

    for vd in view_definitions:
        resource_type = vd.get("resource")
        if not resource_type:
            continue

        resource_columns = virtual_columns_by_resource.setdefault(resource_type, {})
        for select in vd.get("select", []):
            for column in select.get("column", []):
                canonical_path = normalize_fhirpath(column.get("path", ""))
                if not canonical_path:
                    continue

                column_name = canonical_path.replace(".", "_").replace("[", "_").replace("]", "")
                if column_name not in resource_columns:
                    resource_columns[column_name] = {
                        "name": column_name,
                        "canonical_path": canonical_path,
                        "description": column.get("description", ""),
                    }

    return {
        resource_type: sorted(columns.values(), key=lambda item: item["name"])
        for resource_type, columns in virtual_columns_by_resource.items()
    }


def build_column_lineage(
    vd: dict,
    target_fqn: str,
    target_column_names: list[str],
    fhir_table_fqn: str,
):
    manifest = {
        "viewdefinition_id": vd.get("id"),
        "target_fqn": target_fqn,
        "source_fhir_table_fqn": fhir_table_fqn,
        "columns": [],
    }

    columns_lineage = []
    select_columns = []
    for select in vd.get("select", []):
        select_columns.extend(select.get("column", []))

    target_name_set = {name.lower() for name in target_column_names}

    for column in select_columns:
        target_column = column.get("name")
        path = column.get("path", "")
        normalized_path = normalize_fhirpath(path)
        from_columns = []

        if target_column and target_column.lower() in target_name_set and normalized_path:
            source_column_name = (
                normalized_path.replace(".", "_").replace("[", "_").replace("]", "")
            )
            from_columns = [f"{fhir_table_fqn}.{source_column_name}"]
            columns_lineage.append(
                {
                    "fromColumns": from_columns,
                    "toColumn": f"{target_fqn}.{target_column}",
                }
            )

        manifest["columns"].append(
            {
                "target_column": target_column,
                "path": path,
                "normalized_path": normalized_path,
                "from_columns": from_columns,
            }
        )

    return columns_lineage, manifest


def write_lineage_artifacts(lineage_manifests: list[dict], output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    manifest_path = os.path.join(output_dir, "column-lineage.json")
    summary_path = os.path.join(output_dir, "column-lineage-summary.json")

    total_columns = 0
    mapped_columns = 0
    view_summaries = []

    for manifest in lineage_manifests:
        columns = manifest.get("columns", [])
        total = len(columns)
        mapped = sum(1 for item in columns if item.get("from_columns"))
        unresolved = total - mapped
        total_columns += total
        mapped_columns += mapped
        view_summaries.append(
            {
                "viewdefinition_id": manifest.get("viewdefinition_id"),
                "target_fqn": manifest.get("target_fqn"),
                "mapped_columns": mapped,
                "unresolved_columns": unresolved,
                "total_columns": total,
            }
        )

    coverage_percent = round((mapped_columns / total_columns) * 100, 2) if total_columns else 0.0
    summary = {
        "view_count": len(lineage_manifests),
        "total_columns": total_columns,
        "mapped_columns": mapped_columns,
        "unresolved_columns": total_columns - mapped_columns,
        "coverage_percent": coverage_percent,
        "views": view_summaries,
    }

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(lineage_manifests, f, indent=2)
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return manifest_path, summary_path, summary
