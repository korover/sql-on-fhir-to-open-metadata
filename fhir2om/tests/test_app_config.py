import os
import tempfile
import textwrap
import unittest

from fhir2om.app_config import load_config, load_filter_pattern


class AppConfigTests(unittest.TestCase):
    def test_load_filter_pattern_defaults_missing_values(self):
        pattern = load_filter_pattern(None)
        self.assertEqual([], pattern.includes)
        self.assertEqual([], pattern.excludes)

    def test_load_filter_pattern_normalizes_none_entries_to_empty_lists(self):
        pattern = load_filter_pattern({"includes": None, "excludes": None})
        self.assertEqual([], pattern.includes)
        self.assertEqual([], pattern.excludes)

    def test_load_config_parses_defaults_and_normalizes_urls(self):
        config_yaml = textwrap.dedent(
            """
            fhir:
              base_url: http://fhir.example/
              auth:
                username: aidbox
                password: secret
            openmetadata:
              host: http://om.example/
              auth:
                username: admin
                password: adminpw
            mappings:
              - om_service: aidbox-postgres
                om_database: aidbox
                om_schema: sof
                fhir_service: aidbox-fhir
            """
        )

        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".yaml") as handle:
            handle.write(config_yaml)
            path = handle.name

        try:
            cfg = load_config(path)
        finally:
            os.unlink(path)

        self.assertEqual("http://fhir.example", cfg.fhir.base_url)
        self.assertEqual("aidbox", cfg.fhir.username)
        self.assertEqual("secret", cfg.fhir.password)
        self.assertEqual("http://om.example", cfg.openmetadata.host)
        self.assertEqual(1, len(cfg.mappings))

        mapping = cfg.mappings[0]
        self.assertEqual("aidbox-postgres", mapping.om_service)
        self.assertEqual("aidbox", mapping.om_database)
        self.assertEqual("sof", mapping.om_schema)
        self.assertEqual("localhost", mapping.connection_host)
        self.assertEqual(5432, mapping.connection_port)
        self.assertEqual("postgres", mapping.connection_user)
        self.assertEqual("", mapping.connection_password)
        self.assertEqual("aidbox-fhir", mapping.fhir_service)
        self.assertEqual("http://fhir.example", mapping.fhir_base_url)
        self.assertEqual([], mapping.table_overrides)
        self.assertIsNone(mapping.omop_cohort_sql_file)
        self.assertIsNone(mapping.omop_cohort_table)

        self.assertTrue(cfg.profiling.enabled)
        self.assertTrue(cfg.profiling.include_views)
        self.assertEqual("PERCENTAGE", cfg.profiling.profile_sample_type)
        self.assertEqual([], cfg.profiling.database_filter_pattern.includes)

    def test_load_config_parses_overrides_and_profiling_configuration(self):
        config_yaml = textwrap.dedent(
            """
            fhir:
              base_url: http://fhir.example/root/
              auth:
                username: aidbox
                password: secret
            openmetadata:
              host: http://om.example/api/
              auth:
                username: admin
                password: adminpw
            profiling:
              enabled: false
              include_views: false
              use_fqn_for_filtering: false
              compute_metrics: false
              compute_table_metrics: false
              compute_column_metrics: false
              profile_sample_type: ROWS
              profile_sample: 25
              randomized_sample: false
              sample_data_count: 10
              thread_count: 2
              timeout_seconds: 120
              database_filter_pattern:
                includes: [aidbox]
              schema_filter_pattern:
                excludes: [tmp]
              table_filter_pattern:
                includes: [sof.*]
                excludes: [sof.ignore_me]
            mappings:
              - om_service: aidbox-postgres
                om_database: aidbox
                om_schema: omop
                connection:
                  host: db.internal
                  port: 15432
                  user: om_user
                  password: om_pw
                fhir_service: aidbox-fhir
                fhir_base_url: http://fhir-mirror.example/base/
                table_overrides:
                  - viewdefinition_id: custom-vd
                    om_table: custom_table
                omop_cohort_sql_file: omop/icu_sepsis_cohort.sql
                omop_cohort_table: icu_sepsis_cohort
            """
        )

        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".yaml") as handle:
            handle.write(config_yaml)
            path = handle.name

        try:
            cfg = load_config(path)
        finally:
            os.unlink(path)

        mapping = cfg.mappings[0]
        self.assertEqual("db.internal", mapping.connection_host)
        self.assertEqual(15432, mapping.connection_port)
        self.assertEqual("om_user", mapping.connection_user)
        self.assertEqual("om_pw", mapping.connection_password)
        self.assertEqual("http://fhir-mirror.example/base", mapping.fhir_base_url)
        self.assertEqual(1, len(mapping.table_overrides))
        self.assertEqual("custom-vd", mapping.table_overrides[0].viewdefinition_id)
        self.assertEqual("custom_table", mapping.table_overrides[0].om_table)
        self.assertEqual("omop/icu_sepsis_cohort.sql", mapping.omop_cohort_sql_file)
        self.assertEqual("icu_sepsis_cohort", mapping.omop_cohort_table)

        profiling = cfg.profiling
        self.assertFalse(profiling.enabled)
        self.assertFalse(profiling.include_views)
        self.assertFalse(profiling.use_fqn_for_filtering)
        self.assertFalse(profiling.compute_metrics)
        self.assertFalse(profiling.compute_table_metrics)
        self.assertFalse(profiling.compute_column_metrics)
        self.assertEqual("ROWS", profiling.profile_sample_type)
        self.assertEqual(25, profiling.profile_sample)
        self.assertFalse(profiling.randomized_sample)
        self.assertEqual(10, profiling.sample_data_count)
        self.assertEqual(2, profiling.thread_count)
        self.assertEqual(120, profiling.timeout_seconds)
        self.assertEqual(["aidbox"], profiling.database_filter_pattern.includes)
        self.assertEqual(["tmp"], profiling.schema_filter_pattern.excludes)
        self.assertEqual(["sof.*"], profiling.table_filter_pattern.includes)
        self.assertEqual(["sof.ignore_me"], profiling.table_filter_pattern.excludes)


if __name__ == "__main__":
    unittest.main()
