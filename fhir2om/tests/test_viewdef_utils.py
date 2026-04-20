import unittest

from fhir2om.app_config import TableOverride
from fhir2om.viewdefs.utils import (
    DOMAIN_CLASSIFICATION,
    PHI_CLASSIFICATION,
    build_column_patches,
    build_extension_patch,
    extract_columns,
    get_tag_value,
    get_viewdefinition_schema,
    vd_to_om_table_name,
)


class ViewDefinitionUtilsTests(unittest.TestCase):
    def test_extract_columns_collects_nested_select_columns(self):
        vd = {
            "select": [
                {
                    "column": [{"name": "top_level"}],
                    "select": [
                        {
                            "column": [{"name": "nested"}],
                            "select": [{"column": [{"name": "deep_nested"}]}],
                        }
                    ],
                }
            ]
        }

        columns = extract_columns(vd)

        self.assertEqual(["top_level", "nested", "deep_nested"], [col["name"] for col in columns])

    def test_get_tag_value_returns_matching_tag_and_none_when_absent(self):
        column = {
            "tag": [
                {"name": "phi", "value": "true"},
                {"name": "domain", "value": "laboratory"},
            ]
        }

        self.assertEqual("true", get_tag_value(column, "phi"))
        self.assertEqual("laboratory", get_tag_value(column, "domain"))
        self.assertIsNone(get_tag_value(column, "ansi/type"))

    def test_vd_to_om_table_name_prefers_override_then_lowercases_name(self):
        vd = {"id": "pt-demographics", "name": "PatientDemographics"}
        overrides = [TableOverride(viewdefinition_id="pt-demographics", om_table="patient_demo")]

        self.assertEqual("patient_demo", vd_to_om_table_name(vd, overrides))
        self.assertEqual("patientdemographics", vd_to_om_table_name(vd, []))
        self.assertEqual("fallback-id", vd_to_om_table_name({"id": "fallback-id"}, []))

    def test_get_viewdefinition_schema_reads_aidbox_extension(self):
        vd = {
            "extension": [
                {"url": "https://example.org/other-extension"},
                {
                    "url": "https://fhir.aidbox.app/fhir/Extension/view-definition",
                    "extension": [
                        {"url": "materialization", "valueCode": "view"},
                        {"url": "schema", "valueString": "omop"},
                    ],
                },
            ]
        }

        self.assertEqual("omop", get_viewdefinition_schema(vd))
        self.assertIsNone(get_viewdefinition_schema({"extension": []}))

    def test_build_extension_patch_returns_none_when_no_supported_metadata_exists(self):
        self.assertIsNone(build_extension_patch({"id": "empty"}))

    def test_build_extension_patch_builds_expected_custom_properties(self):
        vd = {
            "url": "http://example.org/ViewDefinition/demo",
            "version": "1.0.0",
            "publisher": "Health Samurai",
            "contact": [
                {
                    "name": "Demo Team",
                    "telecom": [
                        {"system": "url", "value": "https://example.org/demo"},
                        {"system": "email", "value": "demo@example.org"},
                    ],
                },
                {"name": "FHIR Guild"},
            ],
            "copyright": "Demo copyright",
            "resource": "Observation",
            "experimental": True,
        }

        patch = build_extension_patch(vd)

        self.assertEqual("add", patch["op"])
        self.assertEqual("/extension", patch["path"])
        self.assertEqual("http://example.org/ViewDefinition/demo", patch["value"]["vd_url"])
        self.assertEqual("1.0.0", patch["value"]["vd_version"])
        self.assertEqual("Health Samurai", patch["value"]["vd_publisher"])
        self.assertEqual(
            "Demo Team (https://example.org/demo); FHIR Guild",
            patch["value"]["vd_contact"],
        )
        self.assertEqual("Demo copyright", patch["value"]["vd_copyright"])
        self.assertEqual("Observation", patch["value"]["vd_resource"])
        self.assertEqual("true", patch["value"]["vd_experimental"])

    def test_build_column_patches_adds_description_and_tags_for_matching_columns(self):
        vd_columns = [
            {
                "name": "Patient_ID",
                "description": "Primary patient identifier",
                "path": "Patient.id",
                "type": "http://hl7.org/fhirpath/System.String",
                "tag": [
                    {"name": "phi", "value": "true"},
                    {"name": "domain", "value": "demographics"},
                    {"name": "ansi/type", "value": "VARCHAR"},
                ],
                "collection": True,
            },
            {
                "name": "admit_time",
                "description": "Admission timestamp",
                "tag": [{"name": "domain", "value": "encounter"}],
            },
            {
                "name": "missing_in_om",
                "description": "Should be skipped",
            },
        ]
        om_columns = [{"name": "patient_id"}, {"name": "admit_time"}]

        patches = build_column_patches(vd_columns, om_columns)

        self.assertEqual(4, len(patches))

        description_patch = next(
            patch for patch in patches if patch["path"] == "/columns/0/description"
        )
        self.assertIn("Primary patient identifier", description_patch["value"])
        self.assertIn("**FHIRPath:** `Patient.id`", description_patch["value"])
        self.assertIn("**FHIR Type:** `System.String`", description_patch["value"])
        self.assertIn("**ANSI SQL Type:** `VARCHAR`", description_patch["value"])
        self.assertIn("**Collection:** `true`", description_patch["value"])

        tags_patch = next(patch for patch in patches if patch["path"] == "/columns/0/tags")
        self.assertEqual(
            [f"{PHI_CLASSIFICATION}.Sensitive", f"{DOMAIN_CLASSIFICATION}.demographics"],
            [tag["tagFQN"] for tag in tags_patch["value"]],
        )

        second_description_patch = next(
            patch for patch in patches if patch["path"] == "/columns/1/description"
        )
        self.assertEqual("Admission timestamp", second_description_patch["value"])

        second_tags_patch = next(patch for patch in patches if patch["path"] == "/columns/1/tags")
        self.assertEqual(
            [f"{DOMAIN_CLASSIFICATION}.encounter"],
            [tag["tagFQN"] for tag in second_tags_patch["value"]],
        )


if __name__ == "__main__":
    unittest.main()
