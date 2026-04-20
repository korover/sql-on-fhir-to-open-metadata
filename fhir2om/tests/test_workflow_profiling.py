import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import click

from fhir2om.app_config import (
    Config,
    FHIRConfig,
    MappingConfig,
    OMConfig,
    ProfilingConfig,
)
from fhir2om.workflows.profiling import (
    cmd_profile_config,
    cmd_profile_run,
    cmd_profile_validate,
)


def make_config(enabled: bool = True) -> Config:
    return Config(
        fhir=FHIRConfig(base_url="http://fhir.example", username="aidbox", password="secret"),
        openmetadata=OMConfig(host="http://om.example", username="admin", password="adminpw"),
        mappings=[
            MappingConfig(
                om_service="aidbox-postgres",
                om_database="aidbox",
                om_schema="sof",
                connection_host="localhost",
                connection_port=5432,
                connection_user="postgres",
                connection_password="pw",
                fhir_service="aidbox-fhir",
                fhir_base_url="http://fhir.example",
            )
        ],
        profiling=ProfilingConfig(enabled=enabled),
    )


class ProfilingWorkflowTests(unittest.TestCase):
    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.get_om_client")
    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    @patch("fhir2om.workflows.profiling.get_generated_output_dir")
    @patch("fhir2om.workflows.profiling.write_profiler_configs")
    def test_cmd_profile_config_generates_configs_from_resolved_targets(
        self,
        mock_write_profiler_configs,
        mock_get_generated_output_dir,
        mock_resolve_profile_targets,
        mock_get_om_rest_client,
        mock_get_om_client,
        mock_load_view_definitions,
    ):
        cfg = make_config()
        mock_load_view_definitions.return_value = [{"id": "pt-demographics"}]
        mock_get_om_client.return_value = (object(), "jwt-token")
        mock_get_om_rest_client.return_value = object()
        mock_resolve_profile_targets.return_value = [
            SimpleNamespace(table_name="patientdemographics")
        ]
        mock_get_generated_output_dir.return_value = "generated"
        mock_write_profiler_configs.return_value = (
            ["generated/profile.yaml"],
            "generated/summary.json",
            {"workflow_count": 1, "target_count": 1},
        )

        cmd_profile_config(cfg, filter_ids=("pt-demographics",), filter_tables=("patientdemographics",))

        mock_load_view_definitions.assert_called_once_with(
            cfg, filter_ids=("pt-demographics",)
        )
        mock_resolve_profile_targets.assert_called_once_with(
            cfg=cfg,
            view_definitions=[{"id": "pt-demographics"}],
            rest=mock_get_om_rest_client.return_value,
            filter_ids=("pt-demographics",),
            filter_tables=("patientdemographics",),
        )
        mock_write_profiler_configs.assert_called_once_with(
            cfg=cfg,
            profiling_cfg=cfg.profiling,
            jwt_token="jwt-token",
            targets=mock_resolve_profile_targets.return_value,
            output_dir="generated",
        )

    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    @patch("fhir2om.workflows.profiling.build_profile_validation_summary")
    @patch("fhir2om.workflows.profiling.get_generated_output_dir")
    @patch("fhir2om.workflows.profiling.write_profile_validation_artifacts")
    def test_cmd_profile_validate_filters_wildcard_targets_when_no_explicit_filters(
        self,
        mock_write_profile_validation_artifacts,
        mock_get_generated_output_dir,
        mock_build_profile_validation_summary,
        mock_resolve_profile_targets,
        mock_load_view_definitions,
        mock_get_om_rest_client,
    ):
        cfg = make_config()
        mock_load_view_definitions.return_value = [{"id": "lab-results"}]
        mock_get_om_rest_client.return_value = object()
        wildcard_target = SimpleNamespace(table_name="*")
        explicit_target = SimpleNamespace(table_name="labresults")
        mock_resolve_profile_targets.return_value = [wildcard_target, explicit_target]
        mock_build_profile_validation_summary.return_value = {"tables": []}
        mock_get_generated_output_dir.return_value = "generated"
        mock_write_profile_validation_artifacts.return_value = (
            "generated/detail.json",
            "generated/summary.json",
            {"profiled_table_count": 1, "table_count": 1},
        )

        cmd_profile_validate(cfg)

        mock_build_profile_validation_summary.assert_called_once_with(
            rest=mock_get_om_rest_client.return_value,
            targets=[explicit_target],
        )

    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.get_om_client")
    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    @patch("fhir2om.workflows.profiling.write_profiler_configs")
    @patch("fhir2om.workflows.profiling.subprocess.run")
    @patch("fhir2om.workflows.profiling.cmd_profile_validate")
    def test_cmd_profile_run_requires_explicit_targets(
        self,
        mock_cmd_profile_validate,
        mock_subprocess_run,
        mock_write_profiler_configs,
        mock_resolve_profile_targets,
        mock_get_om_rest_client,
        mock_get_om_client,
        mock_load_view_definitions,
    ):
        cfg = make_config()
        mock_load_view_definitions.return_value = [{"id": "pt-demographics"}]
        mock_get_om_client.return_value = (object(), "jwt-token")
        mock_get_om_rest_client.return_value = object()
        mock_resolve_profile_targets.return_value = [SimpleNamespace(table_name="*")]

        cmd_profile_run(cfg)

        mock_write_profiler_configs.assert_not_called()
        mock_subprocess_run.assert_not_called()
        mock_cmd_profile_validate.assert_not_called()

    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.get_om_client")
    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    @patch("fhir2om.workflows.profiling.get_generated_output_dir")
    @patch("fhir2om.workflows.profiling.write_profiler_configs")
    @patch("fhir2om.workflows.profiling.subprocess.run")
    @patch("fhir2om.workflows.profiling.cmd_profile_validate")
    def test_cmd_profile_run_executes_generated_workflows_and_validates(
        self,
        mock_cmd_profile_validate,
        mock_subprocess_run,
        mock_write_profiler_configs,
        mock_get_generated_output_dir,
        mock_resolve_profile_targets,
        mock_get_om_rest_client,
        mock_get_om_client,
        mock_load_view_definitions,
    ):
        cfg = make_config()
        mock_load_view_definitions.return_value = [{"id": "pt-demographics"}]
        mock_get_om_client.return_value = (object(), "jwt-token")
        mock_get_om_rest_client.return_value = object()
        explicit_target = SimpleNamespace(table_name="patientdemographics")
        mock_resolve_profile_targets.return_value = [explicit_target]
        mock_get_generated_output_dir.return_value = "generated"
        mock_write_profiler_configs.return_value = (
            ["generated/profile-a.yaml", "generated/profile-b.yaml"],
            "generated/summary.json",
            {"workflow_count": 2, "target_count": 1},
        )
        mock_subprocess_run.return_value = SimpleNamespace(
            stdout="ok",
            stderr="minor warning",
            returncode=0,
        )

        cmd_profile_run(cfg, filter_ids=("pt-demographics",))

        self.assertEqual(2, mock_subprocess_run.call_count)
        mock_cmd_profile_validate.assert_called_once_with(
            cfg,
            filter_ids=("pt-demographics",),
            filter_tables=(),
        )

    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.get_om_client")
    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    @patch("fhir2om.workflows.profiling.get_generated_output_dir")
    @patch("fhir2om.workflows.profiling.write_profiler_configs")
    @patch("fhir2om.workflows.profiling.subprocess.run")
    @patch("fhir2om.workflows.profiling.cmd_profile_validate")
    def test_cmd_profile_run_raises_click_exception_on_profiler_failure(
        self,
        mock_cmd_profile_validate,
        mock_subprocess_run,
        mock_write_profiler_configs,
        mock_get_generated_output_dir,
        mock_resolve_profile_targets,
        mock_get_om_rest_client,
        mock_get_om_client,
        mock_load_view_definitions,
    ):
        cfg = make_config()
        mock_load_view_definitions.return_value = [{"id": "pt-demographics"}]
        mock_get_om_client.return_value = (object(), "jwt-token")
        mock_get_om_rest_client.return_value = object()
        mock_resolve_profile_targets.return_value = [SimpleNamespace(table_name="patientdemographics")]
        mock_get_generated_output_dir.return_value = "generated"
        mock_write_profiler_configs.return_value = (
            ["generated/profile-a.yaml"],
            "generated/summary.json",
            {"workflow_count": 1, "target_count": 1},
        )
        mock_subprocess_run.return_value = SimpleNamespace(
            stdout="",
            stderr="boom",
            returncode=2,
        )

        with self.assertRaises(click.ClickException):
            cmd_profile_run(cfg, filter_tables=("patientdemographics",))

        mock_cmd_profile_validate.assert_not_called()

    @patch("fhir2om.workflows.profiling.load_view_definitions")
    @patch("fhir2om.workflows.profiling.get_om_client")
    @patch("fhir2om.workflows.profiling.get_om_rest_client")
    @patch("fhir2om.workflows.profiling.resolve_profile_targets")
    def test_profile_commands_respect_disabled_profiling(
        self,
        mock_resolve_profile_targets,
        mock_get_om_rest_client,
        mock_get_om_client,
        mock_load_view_definitions,
    ):
        cfg = make_config(enabled=False)

        cmd_profile_config(cfg)
        cmd_profile_run(cfg)

        mock_load_view_definitions.assert_not_called()
        mock_get_om_client.assert_not_called()
        mock_get_om_rest_client.assert_not_called()
        mock_resolve_profile_targets.assert_not_called()


if __name__ == "__main__":
    unittest.main()
