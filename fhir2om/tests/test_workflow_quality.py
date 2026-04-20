import unittest

from fhir2om.app_config import Config, FHIRConfig, MappingConfig, OMConfig
from fhir2om.workflows.quality import (
    QUALITY_TEST_DEFINITIONS,
    build_quality_plan,
    build_quality_rules_for_viewdefinition,
    build_quality_suite_request,
    build_quality_test_case_request,
    build_quality_test_definition_requests,
    build_quality_validation_summary,
    build_test_case_parameter_map,
    substitute_sql_template,
    serialize_parameter_value,
)


class WorkflowQualityTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(
            fhir=FHIRConfig(base_url="http://fhir", username="user", password="pass"),
            openmetadata=OMConfig(host="http://om", username="user", password="pass"),
            mappings=[
                MappingConfig(
                    om_service="aidbox-postgres",
                    om_database="aidbox",
                    om_schema="sof",
                    connection_host="localhost",
                    connection_port=5432,
                    connection_user="postgres",
                    connection_password="postgres",
                    fhir_service="aidbox-fhir",
                    fhir_base_url="http://fhir",
                )
            ],
            profiling=None,
        )

    def test_hospital_encounters_generates_context_reference_and_coding_rules(self):
        vd = {
            "id": "hospital-encounters",
            "name": "HospitalEncounters",
            "title": "Hospital Encounters",
            "resource": "Encounter",
            "description": "One row per hospital stay.",
            "where": [
                {
                    "path": "identifier.where(system = 'http://mimic.mit.edu/fhir/mimic/identifier/encounter-hosp').exists()"
                }
            ],
            "select": [
                {
                    "column": [
                        {"name": "encounter_id", "path": "getResourceKey()"},
                        {"name": "patient_id", "path": "subject.getReferenceKey(Patient)"},
                        {
                            "name": "admit_source",
                            "path": "hospitalization.admitSource.coding.where(system = 'http://mimic.mit.edu/fhir/mimic/CodeSystem/mimic-admit-source').code",
                        },
                    ]
                }
            ],
        }

        rules = build_quality_rules_for_viewdefinition(vd)
        definitions = {rule["definition"] for rule in rules}

        self.assertIn("vd_row_grain_conformance", definitions)
        self.assertIn("vd_context_membership_conformance", definitions)
        self.assertIn("vd_reference_target_conformance", definitions)
        self.assertIn("vd_coding_system_conformance", definitions)

    def test_medication_orders_generates_parent_child_stability(self):
        vd = {
            "id": "medication-orders",
            "name": "MedicationOrders",
            "resource": "MedicationRequest",
            "description": "Unnests dosage instructions.",
            "select": [
                {
                    "forEachOrNull": "dosageInstruction",
                    "column": [
                        {"name": "order_id", "path": "getResourceKey()"},
                        {"name": "patient_id", "path": "subject.getReferenceKey(Patient)"},
                        {"name": "encounter_id", "path": "encounter.getReferenceKey(Encounter)"},
                        {"name": "medication_id", "path": "medicationReference.getReferenceKey(Medication)"},
                        {"name": "status", "path": "status"},
                        {"name": "order_date", "path": "authoredOn"},
                        {"name": "dose_value", "path": "doseAndRate.doseQuantity.value"},
                    ],
                }
            ],
        }

        rules = build_quality_rules_for_viewdefinition(vd)
        parent_child_rules = [
            rule for rule in rules if rule["definition"] == "vd_parent_child_stability_conformance"
        ]
        row_grain_rules = [rule for rule in rules if rule["definition"] == "vd_row_grain_conformance"]

        self.assertEqual(1, len(parent_child_rules))
        self.assertEqual(["order_id"], parent_child_rules[0]["parameters"]["parent_key_columns"])
        self.assertEqual(1, len(row_grain_rules))
        self.assertTrue(row_grain_rules[0]["parameters"]["allow_duplicates"])

    def test_build_quality_plan_adds_table_fqn_summary(self):
        vd = {
            "id": "lab-results",
            "name": "LabResults",
            "resource": "Observation",
            "description": "Lab events.",
            "where": [{"path": "meta.profile.where($this = 'lab-profile').exists()"}],
            "select": [
                {
                    "column": [
                        {"name": "obs_id", "path": "getResourceKey()"},
                        {"name": "patient_id", "path": "subject.getReferenceKey(Patient)"},
                        {
                            "name": "mimic_itemid",
                            "path": "code.coding.where(system = 'http://mimic.mit.edu/fhir/mimic/CodeSystem/mimic-d-labitems').code",
                        },
                        {"name": "collection_time", "path": "effectiveDateTime"},
                    ]
                }
            ],
        }

        from unittest.mock import patch

        with patch("fhir2om.workflows.quality.load_view_definitions", return_value=[vd]):
            plan = build_quality_plan(self.cfg)

        self.assertEqual(1, plan["summary"]["view_count"])
        self.assertGreater(plan["summary"]["rule_count"], 0)
        self.assertEqual(
            "aidbox-postgres.aidbox.sof.labresults",
            plan["views"][0]["table_fqn"],
        )

    def test_build_quality_test_definition_requests_includes_expected_templates(self):
        definitions = {
            item["name"]: item for item in build_quality_test_definition_requests()
        }

        self.assertIn("vd_reference_target_conformance", definitions)
        self.assertEqual(
            "TABLE",
            definitions["vd_reference_target_conformance"]["entityType"],
        )
        self.assertIn(
            "{table}",
            definitions["vd_reference_target_conformance"]["sqlExpression"],
        )

    def test_build_quality_test_case_request_serializes_parameters(self):
        view_plan = {
            "viewdefinition_id": "icu-stays",
            "table_fqn": "aidbox-postgres.aidbox.sof.icustays",
        }
        rule = {
            "rule_id": "icu-stays.row-grain",
            "definition": "vd_row_grain_conformance",
            "description": "desc",
            "parameters": {
                "grain_columns": ["stay_id"],
                "allow_duplicates": False,
                "conflict_columns": [],
            },
        }

        request = build_quality_test_case_request(view_plan, rule)

        self.assertEqual("icu-stays.row-grain", request["name"])
        self.assertEqual(
            "<#E::table::aidbox-postgres.aidbox.sof.icustays>",
            request["entityLink"],
        )
        serialized = {item["name"]: item["value"] for item in request["parameterValues"]}
        self.assertEqual("false", serialized["allow_duplicates"])
        self.assertEqual("stay_id", serialized["grain_columns"])
        self.assertEqual("", serialized["conflict_columns"])

    def test_build_quality_suite_request_uses_table_fqn_for_basic_suite(self):
        request = build_quality_suite_request(
            {
                "viewdefinition_id": "lab-results",
                "table_fqn": "aidbox-postgres.aidbox.sof.labresults",
            }
        )
        self.assertEqual("aidbox-postgres.aidbox.sof.labresults.testSuite", request["name"])
        self.assertEqual(
            "aidbox-postgres.aidbox.sof.labresults",
            request["basicEntityReference"],
        )

    def test_serialize_parameter_value_json_encodes_structured_values(self):
        self.assertEqual('["a", "b"]', serialize_parameter_value("allowed_systems", ["a", "b"]))
        self.assertEqual("true", serialize_parameter_value("required_pairing", True))

    def test_build_quality_validation_summary_uses_rest_readback(self):
        plan = {
            "views": [
                {
                    "viewdefinition_id": "lab-results",
                    "table_fqn": "aidbox-postgres.aidbox.sof.labresults",
                    "rules": [
                        {"rule_id": "lab-results.row-grain", "definition": "vd_row_grain_conformance"},
                        {
                            "rule_id": "lab-results.context-membership",
                            "definition": "vd_context_membership_conformance",
                        },
                    ],
                }
            ]
        }
        rest = unittest.mock.Mock()
        rest.get_test_definition_by_name.side_effect = (
            lambda name: {"name": name, "enabled": True, "entityType": "TABLE"}
            if name in QUALITY_TEST_DEFINITIONS
            else None
        )
        rest.get_test_suite_by_name.return_value = {
            "name": "aidbox-postgres.aidbox.sof.labresults.testSuite",
            "basicEntityReference": {
                "fullyQualifiedName": "aidbox-postgres.aidbox.sof.labresults"
            },
        }
        rest.list_test_cases.return_value = [
            {
                "name": "lab-results.row-grain",
                "entityStatus": "Unprocessed",
                "fullyQualifiedName": 'aidbox-postgres.aidbox.sof.labresults."lab-results.row-grain"',
            }
        ]
        rest.get_test_case_results.side_effect = [
            {
                "data": [
                    {
                        "testCaseStatus": "Success",
                        "timestamp": 123456,
                        "result": "ok",
                    }
                ]
            },
            {"data": []},
        ]

        summary = build_quality_validation_summary(rest, plan)

        self.assertEqual(len(QUALITY_TEST_DEFINITIONS), summary["summary"]["definition_count"])
        self.assertEqual(1, summary["summary"]["suite_count"])
        self.assertEqual(2, summary["summary"]["expected_test_case_count"])
        self.assertEqual(1, summary["summary"]["present_test_case_count"])
        self.assertEqual(1, summary["summary"]["executed_test_case_count"])
        self.assertEqual(1, summary["summary"]["successful_test_case_count"])
        self.assertTrue(summary["views"][0]["suite_exists"])
        self.assertEqual("Unprocessed", summary["views"][0]["rules"][0]["entityStatus"])
        self.assertEqual("Success", summary["views"][0]["rules"][0]["latestResultStatus"])
        self.assertFalse(summary["views"][0]["rules"][1]["exists"])

    def test_substitute_sql_template_renders_table_and_parameters(self):
        sql = "SELECT * FROM {table} WHERE {{target_column}} IS NULL"
        rendered = substitute_sql_template(
            sql,
            "aidbox-postgres.aidbox.sof.labresults",
            {"target_column": "patient_id"},
        )
        self.assertEqual("SELECT * FROM sof.labresults WHERE patient_id IS NULL", rendered)

    def test_build_test_case_parameter_map_extracts_values(self):
        params = build_test_case_parameter_map(
            {
                "parameterValues": [
                    {"name": "target_column", "value": "patient_id"},
                    {"name": "reference_kind", "value": "subject"},
                ]
            }
        )
        self.assertEqual(
            {"target_column": "patient_id", "reference_kind": "subject"},
            params,
        )


if __name__ == "__main__":
    unittest.main()
