import unittest
from unittest.mock import MagicMock, patch

from fhir2om.app_config import (
    Config,
    FHIRConfig,
    MappingConfig,
    OMConfig,
    ProfilingConfig,
)
from fhir2om.workflows.helpers import (
    build_mapping_subset_config,
    get_generated_output_dir,
    get_omop_mappings,
    load_view_definitions,
)


def make_config() -> Config:
    return Config(
        fhir=FHIRConfig(base_url="http://example", username="u", password="p"),
        openmetadata=OMConfig(host="http://om", username="admin", password="secret"),
        mappings=[
            MappingConfig(
                om_service="svc1",
                om_database="db1",
                om_schema="sof",
                connection_host="localhost",
                connection_port=5432,
                connection_user="postgres",
                connection_password="pw",
                fhir_service="fhir1",
                fhir_base_url="http://example",
            ),
            MappingConfig(
                om_service="svc2",
                om_database="db2",
                om_schema="sof",
                connection_host="localhost",
                connection_port=5432,
                connection_user="postgres",
                connection_password="pw",
                fhir_service="fhir2",
                fhir_base_url="http://example",
                omop_cohort_sql_file="omop/icu_sepsis_cohort.sql",
                omop_cohort_table="icu_sepsis_cohort",
            ),
        ],
        profiling=ProfilingConfig(),
    )


class WorkflowHelpersTests(unittest.TestCase):
    def test_get_omop_mappings_filters_expected_subset(self):
        cfg = make_config()
        mappings = get_omop_mappings(cfg)
        self.assertEqual(1, len(mappings))
        self.assertEqual("svc2", mappings[0].om_service)

    def test_build_mapping_subset_config_preserves_shared_sections(self):
        cfg = make_config()
        subset = build_mapping_subset_config(cfg, [cfg.mappings[1]])
        self.assertIs(cfg.fhir, subset.fhir)
        self.assertIs(cfg.openmetadata, subset.openmetadata)
        self.assertIs(cfg.profiling, subset.profiling)
        self.assertEqual([cfg.mappings[1]], subset.mappings)

    @patch("fhir2om.workflows.helpers.FHIRClient")
    def test_load_view_definitions_applies_filter_ids(self, mock_client_cls):
        cfg = make_config()
        mock_client = MagicMock()
        mock_client.get_view_definitions.return_value = [
            {"id": "a"},
            {"id": "b"},
            {"id": "c"},
        ]
        mock_client_cls.return_value = mock_client

        result = load_view_definitions(cfg, filter_ids=("b", "c"))

        self.assertEqual([{"id": "b"}, {"id": "c"}], result)
        mock_client_cls.assert_called_once_with(cfg.fhir)

    def test_generated_output_dir_points_to_package_generated_folder(self):
        path = get_generated_output_dir()
        self.assertTrue(path.endswith("fhir2om/generated") or path.endswith("fhir2om\\generated"))


if __name__ == "__main__":
    unittest.main()
