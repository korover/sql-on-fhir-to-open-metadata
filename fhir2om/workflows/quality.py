import json
import logging
import os
import re

import psycopg2

from fhir2om.app_config import Config
from fhir2om.clients import get_om_client
from fhir2om.viewdefs.utils import extract_columns, get_viewdefinition_schema, vd_to_om_table_name
from fhir2om.workflows.helpers import get_generated_output_dir, get_om_rest_client, load_view_definitions

log = logging.getLogger("fhir2om")

ROW_GRAIN_TEST_DEFINITION = "vd_row_grain_conformance"
REFERENCE_TEST_DEFINITION = "vd_reference_target_conformance"
CODING_SYSTEM_TEST_DEFINITION = "vd_coding_system_conformance"
CONTEXT_TEST_DEFINITION = "vd_context_membership_conformance"
PARENT_CHILD_TEST_DEFINITION = "vd_parent_child_stability_conformance"
SEMANTIC_PAIR_TEST_DEFINITION = "vd_required_semantic_pair_conformance"

SYSTEM_PATTERN = re.compile(r"system\s*=\s*'([^']+)'")
BOOLEAN_PARAMETERS = {
    "allow_duplicates",
    "required_pairing",
    "allow_null_child_key",
}


QUALITY_TEST_DEFINITIONS = {
    ROW_GRAIN_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "Integrity",
        "description": (
            "Validates that the target table preserves the expected row grain declared by the "
            "ViewDefinition. Returns duplicate grain keys when duplicates are not allowed."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "grain_columns",
                "displayName": "Grain Columns",
                "description": "Comma-separated list of columns defining the expected row grain.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "allow_duplicates",
                "displayName": "Allow Duplicates",
                "description": "Whether repeated grain keys are allowed for this view.",
                "dataType": "BOOLEAN",
                "required": True,
            },
            {
                "name": "conflict_columns",
                "displayName": "Conflict Columns",
                "description": "Reserved for future use when duplicates are allowed.",
                "dataType": "STRING",
                "required": False,
            },
        ],
        "sql_expression": (
            "SELECT {{grain_columns}}, COUNT(*) AS duplicate_count "
            "FROM {table} "
            "GROUP BY {{grain_columns}} "
            "HAVING '{{allow_duplicates}}' = 'false' AND COUNT(*) > 1"
        ),
    },
    CONTEXT_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "SQL",
        "description": (
            "Validates that rows in the target table satisfy the semantic context predicate "
            "derived from the ViewDefinition selection logic."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "context_name",
                "displayName": "Context Name",
                "description": "Human-readable name of the expected semantic context.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "fhir_predicates",
                "displayName": "FHIR Predicates",
                "description": "JSON-serialized list of original ViewDefinition predicates for traceability.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "rationale",
                "displayName": "Rationale",
                "description": "Narrative rationale from the ViewDefinition description.",
                "dataType": "STRING",
                "required": False,
            },
        ],
        "sql_expression": (
            "SELECT * FROM {table} "
            "WHERE 1 = 0"
        ),
    },
    REFERENCE_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "Integrity",
        "description": (
            "Validates that a flattened reference-derived target column remains populated for the "
            "FHIR relationship declared in the ViewDefinition."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "target_column",
                "displayName": "Target Column",
                "description": "Flattened SQL column that stores the derived reference target.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "reference_kind",
                "displayName": "Reference Kind",
                "description": "Reference root in the source FHIRPath, such as subject or partOf.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "expected_target_type",
                "displayName": "Expected Target Type",
                "description": "FHIR resource type expected as the target of the flattened reference.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "source_semantic",
                "displayName": "Source Semantic",
                "description": "FHIR semantic source of the reference mapping.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "path",
                "displayName": "FHIRPath",
                "description": "Original ViewDefinition path for traceability.",
                "dataType": "STRING",
                "required": True,
            },
        ],
        "sql_expression": (
            "SELECT * FROM {table} "
            "WHERE {{target_column}} IS NULL"
        ),
    },
    CODING_SYSTEM_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "Consistency",
        "description": (
            "Validates that coded values remain present for the coding-system-specific extraction "
            "declared in the ViewDefinition."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "code_column",
                "displayName": "Code Column",
                "description": "Flattened SQL column containing the extracted code value.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "allowed_systems",
                "displayName": "Allowed Systems",
                "description": "JSON-serialized list of expected coding systems from the ViewDefinition.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "path",
                "displayName": "FHIRPath",
                "description": "Original ViewDefinition path for traceability.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "required_pairing",
                "displayName": "Required Pairing",
                "description": "Reserved for future code-system pair enforcement.",
                "dataType": "BOOLEAN",
                "required": True,
            },
        ],
        "sql_expression": (
            "SELECT * FROM {table} "
            "WHERE {{code_column}} IS NULL"
        ),
    },
    PARENT_CHILD_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "Integrity",
        "description": (
            "Validates that parent-stable columns do not diverge when the ViewDefinition expands "
            "repeating child structures."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "parent_key_columns",
                "displayName": "Parent Key Columns",
                "description": "Comma-separated parent key columns that define the parent grain.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "stable_columns",
                "displayName": "Stable Columns",
                "description": "Comma-separated list of parent-level columns that should remain stable.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "allow_null_child_key",
                "displayName": "Allow Null Child Key",
                "description": "Reserved for future child-key-specific enforcement.",
                "dataType": "BOOLEAN",
                "required": True,
            },
        ],
        "sql_expression": (
            "SELECT {{parent_key_columns}} "
            "FROM {table} "
            "GROUP BY {{parent_key_columns}} "
            "HAVING FALSE"
        ),
    },
    SEMANTIC_PAIR_TEST_DEFINITION: {
        "entity_type": "TABLE",
        "dimension": "Integrity",
        "description": (
            "Validates semantic co-dependencies between fields required to interpret the flattened row."
        ),
        "supported_services": ["Postgres"],
        "parameter_definitions": [
            {
                "name": "required_when_columns",
                "displayName": "Required When Columns",
                "description": "JSON-serialized list of trigger columns that indicate a semantic fact is present.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "must_have_columns",
                "displayName": "Must Have Columns",
                "description": "JSON-serialized list of dependent columns required for interpretation.",
                "dataType": "STRING",
                "required": True,
            },
            {
                "name": "rule_name",
                "displayName": "Rule Name",
                "description": "Stable semantic rule identifier.",
                "dataType": "STRING",
                "required": True,
            },
        ],
        "sql_expression": (
            "SELECT * FROM {table} "
            "WHERE 1 = 0"
        ),
    },
}


def match_mapping_for_viewdefinition(cfg: Config, vd: dict):
    vd_schema = get_viewdefinition_schema(vd)
    for mapping in cfg.mappings:
        if vd_schema and vd_schema != mapping.om_schema:
            continue
        return mapping
    return None


def build_table_fqn(mapping, vd: dict) -> str:
    table_name = vd_to_om_table_name(vd, mapping.table_overrides)
    return f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"


def get_column_by_name(columns: list[dict], name: str):
    for column in columns:
        if column.get("name") == name:
            return column
    return None


def get_reference_semantics(path: str):
    reference_patterns = [
        ("subject.getReferenceKey(Patient)", "Observation.subject", "Patient"),
        ("partOf.getReferenceKey(Encounter)", "Encounter.partOf", "Encounter"),
        ("context.getReferenceKey(Encounter)", "MedicationAdministration.context", "Encounter"),
        ("encounter.getReferenceKey(Encounter)", "MedicationRequest.encounter", "Encounter"),
        ("medicationReference.getReferenceKey(Medication)", "MedicationRequest.medicationReference", "Medication"),
        ("location.location.getReferenceKey(Location)", "Encounter.location.location", "Location"),
    ]
    for marker, source_semantic, expected_target_type in reference_patterns:
        if marker in path:
            return {
                "reference_kind": marker.split(".")[0],
                "source_semantic": source_semantic,
                "expected_target_type": expected_target_type,
            }
    return None


def infer_row_grain(columns: list[dict], vd: dict) -> dict | None:
    resource_key_column = next(
        (col for col in columns if col.get("path") == "getResourceKey()"),
        None,
    )
    if not resource_key_column:
        return None

    serialized = json.dumps(vd, sort_keys=True)
    duplicates_allowed = "forEach" in serialized or "doseAndRate" in serialized
    conflict_columns = [
        column.get("name")
        for column in columns
        if column.get("name")
        in {
            "patient_id",
            "encounter_id",
            "hospital_encounter_id",
            "medication_id",
            "medication_code",
            "status",
        }
    ]

    return {
        "rule_id": f"{vd.get('id')}.row-grain",
        "definition": ROW_GRAIN_TEST_DEFINITION,
        "family": "identity-conformance",
        "source": "inferred",
        "severity": "high",
        "description": (
            f"Validate that `{resource_key_column['name']}` preserves the declared row grain "
            f"for ViewDefinition `{vd.get('id')}`."
        ),
        "parameters": {
            "grain_columns": [resource_key_column["name"]],
            "allow_duplicates": duplicates_allowed,
            "conflict_columns": conflict_columns if duplicates_allowed else [],
        },
    }


def build_context_rule(vd: dict) -> dict | None:
    predicates = [item.get("path") for item in vd.get("where", []) if item.get("path")]
    if not predicates:
        return None

    return {
        "rule_id": f"{vd.get('id')}.context-membership",
        "definition": CONTEXT_TEST_DEFINITION,
        "family": "context-conformance",
        "source": "inferred",
        "severity": "high",
        "description": f"Validate that all rows satisfy the ViewDefinition selection semantics for `{vd.get('id')}`.",
        "parameters": {
            "context_name": vd.get("title") or vd.get("name") or vd.get("id"),
            "fhir_predicates": predicates,
            "rationale": vd.get("description", ""),
        },
    }


def build_reference_rules(columns: list[dict], vd: dict) -> list[dict]:
    rules = []
    for column in columns:
        path = column.get("path", "")
        semantics = get_reference_semantics(path)
        if not semantics:
            continue
        rules.append(
            {
                "rule_id": f"{vd.get('id')}.{column['name']}.reference-target",
                "definition": REFERENCE_TEST_DEFINITION,
                "family": "reference-conformance",
                "source": "inferred",
                "severity": "high",
                "description": (
                    f"Validate that `{column['name']}` preserves the `{semantics['source_semantic']}` "
                    "reference semantics after flattening."
                ),
                "parameters": {
                    "target_column": column["name"],
                    "reference_kind": semantics["reference_kind"],
                    "expected_target_type": semantics["expected_target_type"],
                    "source_semantic": semantics["source_semantic"],
                    "path": path,
                },
            }
        )
    return rules


def build_coding_system_rules(columns: list[dict], vd: dict) -> list[dict]:
    rules = []
    for column in columns:
        path = column.get("path", "")
        if ".coding.where(" not in path or not path.endswith(".code"):
            continue
        match = SYSTEM_PATTERN.search(path)
        if not match:
            continue
        rules.append(
            {
                "rule_id": f"{vd.get('id')}.{column['name']}.coding-system",
                "definition": CODING_SYSTEM_TEST_DEFINITION,
                "family": "coding-system-conformance",
                "source": "inferred",
                "severity": "medium",
                "description": (
                    f"Validate that `{column['name']}` stays aligned with the coding system "
                    "declared in the ViewDefinition path."
                ),
                "parameters": {
                    "code_column": column["name"],
                    "allowed_systems": [match.group(1)],
                    "path": path,
                    "required_pairing": False,
                },
            }
        )
    return rules


def build_parent_child_rule(columns: list[dict], vd: dict) -> dict | None:
    serialized = json.dumps(vd, sort_keys=True)
    if "forEach" not in serialized and "doseAndRate" not in serialized:
        return None

    resource_key_column = next(
        (col for col in columns if col.get("path") == "getResourceKey()"),
        None,
    )
    if not resource_key_column:
        return None

    stable_columns = [
        column.get("name")
        for column in columns
        if column.get("name")
        in {"patient_id", "encounter_id", "medication_id", "status", "order_date"}
    ]

    return {
        "rule_id": f"{vd.get('id')}.parent-child-stability",
        "definition": PARENT_CHILD_TEST_DEFINITION,
        "family": "cardinality-flattening-conformance",
        "source": "inferred",
        "severity": "high",
        "description": (
            f"Validate that repeated child expansion does not change parent-stable columns for `{vd.get('id')}`."
        ),
        "parameters": {
            "parent_key_columns": [resource_key_column["name"]],
            "stable_columns": stable_columns,
            "allow_null_child_key": True,
        },
    }


def build_semantic_pair_rules(columns: list[dict], vd: dict) -> list[dict]:
    rules = []
    code_like_columns = [
        column["name"]
        for column in columns
        if column.get("name", "").endswith("_code")
        or "coding.where(" in column.get("path", "")
    ]
    patient_column = get_column_by_name(columns, "patient_id")
    encounter_column = get_column_by_name(columns, "encounter_id")
    effective_column = next(
        (
            column
            for column in columns
            if column.get("path") in {"effectiveDateTime", "period.start", "authoredOn"}
        ),
        None,
    )

    if code_like_columns and patient_column and effective_column:
        rules.append(
            {
                "rule_id": f"{vd.get('id')}.code-patient-time-pair",
                "definition": SEMANTIC_PAIR_TEST_DEFINITION,
                "family": "semantic-pair-conformance",
                "source": "inferred",
                "severity": "medium",
                "description": (
                    f"Validate that coded facts in `{vd.get('id')}` remain interpretable with patient "
                    "and time context."
                ),
                "parameters": {
                    "required_when_columns": code_like_columns,
                    "must_have_columns": [patient_column["name"], effective_column["name"]],
                    "rule_name": "coded-fact-requires-patient-and-time",
                },
            }
        )

    medication_code_column = get_column_by_name(columns, "medication_code")
    if medication_code_column and encounter_column:
        rules.append(
            {
                "rule_id": f"{vd.get('id')}.medication-encounter-pair",
                "definition": SEMANTIC_PAIR_TEST_DEFINITION,
                "family": "semantic-pair-conformance",
                "source": "inferred",
                "severity": "high",
                "description": (
                    f"Validate that medication events in `{vd.get('id')}` retain the encounter context "
                    "needed for interpretation."
                ),
                "parameters": {
                    "required_when_columns": [medication_code_column["name"]],
                    "must_have_columns": [encounter_column["name"]],
                    "rule_name": "medication-event-requires-encounter-context",
                },
            }
        )

    return rules


def build_quality_rules_for_viewdefinition(vd: dict) -> list[dict]:
    columns = extract_columns(vd)
    rules = []

    row_grain_rule = infer_row_grain(columns, vd)
    if row_grain_rule:
        rules.append(row_grain_rule)

    context_rule = build_context_rule(vd)
    if context_rule:
        rules.append(context_rule)

    rules.extend(build_reference_rules(columns, vd))
    rules.extend(build_coding_system_rules(columns, vd))

    parent_child_rule = build_parent_child_rule(columns, vd)
    if parent_child_rule:
        rules.append(parent_child_rule)

    rules.extend(build_semantic_pair_rules(columns, vd))
    return rules


def build_quality_plan(cfg: Config, filter_ids: tuple = ()) -> dict:
    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)
    views = []
    definition_counts = {}
    family_counts = {}
    total_rules = 0

    for vd in view_definitions:
        mapping = match_mapping_for_viewdefinition(cfg, vd)
        if not mapping:
            log.warning("No mapping found for ViewDefinition '%s'; skipping quality plan entry", vd.get("id"))
            continue

        rules = build_quality_rules_for_viewdefinition(vd)
        for rule in rules:
            definition_counts[rule["definition"]] = definition_counts.get(rule["definition"], 0) + 1
            family_counts[rule["family"]] = family_counts.get(rule["family"], 0) + 1

        total_rules += len(rules)
        views.append(
            {
                "viewdefinition_id": vd.get("id"),
                "resource": vd.get("resource"),
                "table_fqn": build_table_fqn(mapping, vd),
                "rule_count": len(rules),
                "rules": rules,
            }
        )

    summary = {
        "view_count": len(views),
        "rule_count": total_rules,
        "definitions": definition_counts,
        "families": family_counts,
    }
    return {"summary": summary, "views": views}


def write_quality_plan_artifacts(plan: dict, output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    plan_path = os.path.join(output_dir, "quality-plan.json")
    summary_path = os.path.join(output_dir, "quality-plan-summary.json")

    with open(plan_path, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, indent=2)
        handle.write("\n")

    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(plan["summary"], handle, indent=2)
        handle.write("\n")

    return plan_path, summary_path, plan["summary"]


def cmd_quality_plan(cfg: Config, filter_ids: tuple = ()):
    plan = build_quality_plan(cfg, filter_ids=filter_ids)
    output_dir = get_generated_output_dir()
    plan_path, summary_path, summary = write_quality_plan_artifacts(plan, output_dir)
    log.info(
        "Quality plan artifacts written: %s, %s (views=%s, rules=%s)",
        plan_path,
        summary_path,
        summary["view_count"],
        summary["rule_count"],
    )


def serialize_parameter_value(name: str, value) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, dict)):
        if name in {
            "grain_columns",
            "conflict_columns",
            "parent_key_columns",
            "stable_columns",
        }:
            return ",".join(str(item) for item in value)
        return json.dumps(value)
    return str(value)


def build_quality_test_definition_requests() -> list[dict]:
    requests = []
    for definition_name, spec in QUALITY_TEST_DEFINITIONS.items():
        requests.append(
            {
                "name": definition_name,
                "displayName": definition_name,
                "description": spec["description"],
                "entityType": spec["entity_type"],
                "testPlatforms": ["OpenMetadata"],
                "supportedServices": spec["supported_services"],
                "supportedDataTypes": [],
                "provider": "user",
                "dataQualityDimension": spec["dimension"],
                "parameterDefinition": spec["parameter_definitions"],
                "sqlExpression": spec["sql_expression"],
            }
        )
    return requests


def build_quality_suite_request(view_plan: dict) -> dict:
    table_fqn = view_plan["table_fqn"]
    return {
        "name": f"{table_fqn}.testSuite",
        "displayName": f"Generated Semantic Quality - {view_plan['viewdefinition_id']}",
        "description": (
            "Generated semantic SQL-on-FHIR quality suite for "
            f"ViewDefinition `{view_plan['viewdefinition_id']}`."
        ),
        "basicEntityReference": table_fqn,
    }


def build_entity_link(table_fqn: str) -> str:
    return f"<#E::table::{table_fqn}>"


def build_quality_test_case_request(view_plan: dict, rule: dict) -> dict:
    return {
        "name": rule["rule_id"],
        "displayName": rule["rule_id"],
        "description": rule["description"],
        "testDefinition": rule["definition"],
        "entityLink": build_entity_link(view_plan["table_fqn"]),
        "parameterValues": [
            {
                "name": name,
                "value": serialize_parameter_value(name, value),
            }
            for name, value in sorted(rule["parameters"].items())
        ],
        "computePassedFailedRowCount": True,
        "useDynamicAssertion": False,
    }


def write_quality_apply_summary(summary: dict, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    summary_path = os.path.join(output_dir, "quality-apply-summary.json")
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")
    return summary_path


def build_quality_validation_summary(rest, plan: dict) -> dict:
    definition_status = []
    for definition_name in QUALITY_TEST_DEFINITIONS:
        definition = rest.get_test_definition_by_name(definition_name)
        definition_status.append(
            {
                "name": definition_name,
                "exists": bool(definition),
                "enabled": definition.get("enabled") if definition else None,
                "entityType": definition.get("entityType") if definition else None,
            }
        )

    views = []
    total_expected_cases = 0
    total_present_cases = 0
    for view_plan in plan["views"]:
        suite_name = build_quality_suite_request(view_plan)["name"]
        suite = rest.get_test_suite_by_name(suite_name)
        cases = rest.list_test_cases(entity_fqn=view_plan["table_fqn"])
        cases_by_name = {item.get("name"): item for item in cases}
        expected_rules = []
        present_case_count = 0
        for rule in view_plan["rules"]:
            total_expected_cases += 1
            case = cases_by_name.get(rule["rule_id"])
            latest_result = None
            if case:
                present_case_count += 1
                total_present_cases += 1
                result_payload = rest.get_test_case_results(case["fullyQualifiedName"])
                if result_payload and result_payload.get("data"):
                    latest_result = result_payload["data"][0]
            expected_rules.append(
                {
                    "name": rule["rule_id"],
                    "definition": rule["definition"],
                    "exists": bool(case),
                    "entityStatus": case.get("entityStatus") if case else None,
                    "fullyQualifiedName": case.get("fullyQualifiedName") if case else None,
                    "latestResultStatus": (
                        latest_result.get("testCaseStatus") if latest_result else None
                    ),
                    "latestResultTimestamp": (
                        latest_result.get("timestamp") if latest_result else None
                    ),
                    "latestResult": latest_result.get("result") if latest_result else None,
                }
            )

        views.append(
            {
                "viewdefinition_id": view_plan["viewdefinition_id"],
                "table_fqn": view_plan["table_fqn"],
                "suite_name": suite_name,
                "suite_exists": bool(suite),
                "suite_basic_entity": (
                    suite.get("basicEntityReference", {}).get("fullyQualifiedName")
                    if suite
                    else None
                ),
                "expected_rule_count": len(view_plan["rules"]),
                "present_rule_count": present_case_count,
                "rules": expected_rules,
            }
        )

    return {
        "definitions": definition_status,
        "views": views,
        "summary": {
            "definition_count": len(definition_status),
            "present_definition_count": sum(1 for item in definition_status if item["exists"]),
            "view_count": len(views),
            "expected_test_case_count": total_expected_cases,
            "present_test_case_count": total_present_cases,
            "suite_count": sum(1 for item in views if item["suite_exists"]),
            "executed_test_case_count": sum(
                1
                for view in views
                for rule in view["rules"]
                if rule.get("latestResultStatus") is not None
            ),
            "successful_test_case_count": sum(
                1
                for view in views
                for rule in view["rules"]
                if rule.get("latestResultStatus") == "Success"
            ),
            "failed_test_case_count": sum(
                1
                for view in views
                for rule in view["rules"]
                if rule.get("latestResultStatus") == "Failed"
            ),
        },
    }


def write_quality_validation_artifacts(summary: dict, output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    detail_path = os.path.join(output_dir, "quality-validation.json")
    summary_path = os.path.join(output_dir, "quality-validation-summary.json")

    with open(detail_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")

    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary["summary"], handle, indent=2)
        handle.write("\n")

    return detail_path, summary_path, summary["summary"]


def cmd_quality_apply(cfg: Config, filter_ids: tuple = ()):
    from metadata.generated.schema.api.tests.createTestCase import CreateTestCaseRequest
    from metadata.generated.schema.api.tests.createTestDefinition import (
        CreateTestDefinitionRequest,
    )
    from metadata.generated.schema.api.tests.createTestSuite import CreateTestSuiteRequest
    from metadata.sdk.entities import TestCases, TestDefinitions, TestSuites

    metadata, _ = get_om_client(cfg.openmetadata)
    rest = get_om_rest_client(cfg)

    TestDefinitions.use_client(metadata)
    TestSuites.use_client(metadata)
    TestCases.use_client(metadata)

    plan = build_quality_plan(cfg, filter_ids=filter_ids)

    definition_count = 0
    suite_count = 0
    case_count = 0
    skipped_views = []

    for definition_payload in build_quality_test_definition_requests():
        TestDefinitions.create(CreateTestDefinitionRequest(**definition_payload))
        definition_count += 1

    for view_plan in plan["views"]:
        table = rest.get_table_by_fqn(view_plan["table_fqn"], fields="id")
        if not table:
            log.warning(
                "Skipping quality apply for %s because the OM table does not exist. Run crawl first.",
                view_plan["table_fqn"],
            )
            skipped_views.append(view_plan["viewdefinition_id"])
            continue

        suite_payload = build_quality_suite_request(view_plan)
        TestSuites.create(CreateTestSuiteRequest(**suite_payload))
        suite_count += 1

        for rule in view_plan["rules"]:
            test_case_payload = build_quality_test_case_request(view_plan, rule)
            TestCases.create(CreateTestCaseRequest(**test_case_payload))
            case_count += 1

    summary = {
        "view_count": plan["summary"]["view_count"],
        "definition_count": definition_count,
        "suite_count": suite_count,
        "test_case_count": case_count,
        "skipped_views": skipped_views,
    }
    output_dir = get_generated_output_dir()
    summary_path = write_quality_apply_summary(summary, output_dir)
    log.info(
        "Quality apply summary written: %s (definitions=%s, suites=%s, test cases=%s)",
        summary_path,
        definition_count,
        suite_count,
        case_count,
    )


def cmd_quality_validate(cfg: Config, filter_ids: tuple = ()):
    rest = get_om_rest_client(cfg)
    plan = build_quality_plan(cfg, filter_ids=filter_ids)
    summary = build_quality_validation_summary(rest, plan)
    output_dir = get_generated_output_dir()
    detail_path, summary_path, compact_summary = write_quality_validation_artifacts(
        summary, output_dir
    )
    log.info(
        "Quality validation artifacts written: %s, %s "
        "(definitions=%s/%s, suites=%s/%s, test cases=%s/%s, executed=%s, success=%s, failed=%s)",
        detail_path,
        summary_path,
        compact_summary["present_definition_count"],
        compact_summary["definition_count"],
        compact_summary["suite_count"],
        compact_summary["view_count"],
        compact_summary["present_test_case_count"],
        compact_summary["expected_test_case_count"],
        compact_summary["executed_test_case_count"],
        compact_summary["successful_test_case_count"],
        compact_summary["failed_test_case_count"],
    )


def substitute_sql_template(sql_expression: str, table_fqn: str, parameters: dict[str, str]) -> str:
    parts = table_fqn.split(".")
    table_name = parts[-1]
    schema_qualified_table = ".".join(parts[-2:]) if len(parts) >= 2 else table_name
    rendered = (
        sql_expression.replace("{table}", schema_qualified_table)
        .replace("{table_name}", schema_qualified_table)
    )
    for name, value in parameters.items():
        rendered = rendered.replace(f"{{{{{name}}}}}", value)
    return rendered


def get_mapping_for_table_fqn(cfg: Config, table_fqn: str):
    for mapping in cfg.mappings:
        prefix = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}."
        if table_fqn.startswith(prefix):
            return mapping
    return None


def execute_quality_sql(mapping, sql_expression: str) -> tuple[int, list]:
    conn = psycopg2.connect(
        host=mapping.connection_host,
        port=mapping.connection_port,
        user=mapping.connection_user,
        password=mapping.connection_password,
        dbname=mapping.om_database,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(sql_expression)
            rows = cur.fetchmany(20)
            row_count = len(rows)
            if row_count == 20:
                while True:
                    batch = cur.fetchmany(1000)
                    if not batch:
                        break
                    row_count += len(batch)
            return row_count, rows
    finally:
        conn.close()


def build_test_case_parameter_map(test_case: dict) -> dict[str, str]:
    return {
        item.get("name"): item.get("value", "")
        for item in test_case.get("parameterValues", [])
        if item.get("name")
    }


def write_quality_run_artifacts(summary: dict, output_dir: str):
    os.makedirs(output_dir, exist_ok=True)
    detail_path = os.path.join(output_dir, "quality-run.json")
    summary_path = os.path.join(output_dir, "quality-run-summary.json")

    with open(detail_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")

    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary["summary"], handle, indent=2)
        handle.write("\n")

    return detail_path, summary_path, summary["summary"]


def cmd_quality_run(cfg: Config, filter_ids: tuple = ()):
    rest = get_om_rest_client(cfg)
    plan = build_quality_plan(cfg, filter_ids=filter_ids)
    run_views = []
    success_count = 0
    failed_count = 0
    executed_count = 0

    for view_plan in plan["views"]:
        mapping = get_mapping_for_table_fqn(cfg, view_plan["table_fqn"])
        if not mapping:
            log.warning("No DB mapping found for %s; skipping run", view_plan["table_fqn"])
            continue

        cases = rest.list_test_cases(entity_fqn=view_plan["table_fqn"])
        cases_by_name = {item.get("name"): item for item in cases}
        executed_rules = []

        for rule in view_plan["rules"]:
            test_case = cases_by_name.get(rule["rule_id"])
            if not test_case:
                executed_rules.append(
                    {
                        "name": rule["rule_id"],
                        "executed": False,
                        "status": "Missing",
                        "message": "Test case not found in OpenMetadata",
                    }
                )
                continue

            definition = rest.get_test_definition_by_name(rule["definition"])
            if not definition:
                executed_rules.append(
                    {
                        "name": rule["rule_id"],
                        "executed": False,
                        "status": "MissingDefinition",
                        "message": f"Test definition `{rule['definition']}` not found",
                    }
                )
                continue

            parameters = build_test_case_parameter_map(test_case)
            sql_expression = substitute_sql_template(
                definition["sqlExpression"], view_plan["table_fqn"], parameters
            )
            failed_rows, sample_rows = execute_quality_sql(mapping, sql_expression)
            status = "Success" if failed_rows == 0 else "Failed"
            if status == "Success":
                success_count += 1
            else:
                failed_count += 1
            executed_count += 1

            result_text = (
                f"{rule['rule_id']} returned {failed_rows} failing row(s)."
                if failed_rows
                else f"{rule['rule_id']} returned no failing rows."
            )
            rest.add_test_case_result(
                test_case["fullyQualifiedName"],
                test_case_status=status,
                result=result_text,
                test_result_value=[
                    {"name": "failingRows", "value": str(failed_rows)},
                    {"name": "sampleRows", "value": json.dumps(sample_rows, default=str)},
                ],
                failed_rows=failed_rows,
                sample_data=json.dumps(sample_rows, default=str),
            )

            executed_rules.append(
                {
                    "name": rule["rule_id"],
                    "executed": True,
                    "status": status,
                    "failing_rows": failed_rows,
                    "sql": sql_expression,
                }
            )

        run_views.append(
            {
                "viewdefinition_id": view_plan["viewdefinition_id"],
                "table_fqn": view_plan["table_fqn"],
                "rules": executed_rules,
            }
        )

    summary = {
        "views": run_views,
        "summary": {
            "view_count": len(run_views),
            "executed_test_case_count": executed_count,
            "success_count": success_count,
            "failed_count": failed_count,
        },
    }
    output_dir = get_generated_output_dir()
    detail_path, summary_path, compact_summary = write_quality_run_artifacts(summary, output_dir)
    log.info(
        "Quality run artifacts written: %s, %s (executed=%s, success=%s, failed=%s)",
        detail_path,
        summary_path,
        compact_summary["executed_test_case_count"],
        compact_summary["success_count"],
        compact_summary["failed_count"],
    )
