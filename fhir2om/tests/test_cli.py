import unittest
from unittest.mock import patch

from click.testing import CliRunner

from fhir2om.cli import cli


class CliTests(unittest.TestCase):
    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_quality_run")
    def test_quality_run_routes_filter_ids(self, mock_cmd_quality_run, mock_load_config):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["quality-run", "--filter-id", "icu-stays", "--filter-id", "lab-results"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_quality_run.assert_called_once_with(
            cfg, filter_ids=("icu-stays", "lab-results")
        )

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_quality_validate_routes_filter_ids(
        self, mock_cmd_quality_validate, mock_load_config
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["quality-validate", "--filter-id", "icu-stays", "--filter-id", "lab-results"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_quality_validate.assert_called_once_with(
            cfg, filter_ids=("icu-stays", "lab-results")
        )

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_quality_apply")
    def test_quality_apply_routes_filter_ids(self, mock_cmd_quality_apply, mock_load_config):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["quality-apply", "--filter-id", "icu-stays", "--filter-id", "lab-results"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_quality_apply.assert_called_once_with(
            cfg, filter_ids=("icu-stays", "lab-results")
        )

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_quality_plan")
    def test_quality_plan_routes_filter_ids(self, mock_cmd_quality_plan, mock_load_config):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["quality-plan", "--filter-id", "icu-stays", "--filter-id", "lab-results"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_quality_plan.assert_called_once_with(
            cfg, filter_ids=("icu-stays", "lab-results")
        )

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_setup")
    @patch("fhir2om.cli.cmd_crawl")
    @patch("fhir2om.cli.cmd_enrich")
    @patch("fhir2om.cli.cmd_lineage")
    @patch("fhir2om.cli.cmd_profile_run")
    @patch("fhir2om.cli.cmd_quality_apply")
    @patch("fhir2om.cli.cmd_quality_run")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_all_runs_profile_when_with_profile_is_set(
        self,
        mock_cmd_quality_validate,
        mock_cmd_quality_run,
        mock_cmd_quality_apply,
        mock_cmd_profile_run,
        mock_cmd_lineage,
        mock_cmd_enrich,
        mock_cmd_crawl,
        mock_cmd_setup,
        mock_load_config,
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["all", "--with-profile", "--filter-id", "e2e-patient-summary"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_setup.assert_called_once_with(cfg)
        mock_cmd_crawl.assert_called_once_with(cfg)
        mock_cmd_enrich.assert_called_once_with(
            cfg, filter_ids=("e2e-patient-summary",)
        )
        mock_cmd_lineage.assert_called_once_with(
            cfg, filter_ids=("e2e-patient-summary",)
        )
        mock_cmd_profile_run.assert_called_once_with(
            cfg, filter_ids=("e2e-patient-summary",)
        )
        mock_cmd_quality_apply.assert_not_called()
        mock_cmd_quality_run.assert_not_called()
        mock_cmd_quality_validate.assert_not_called()

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_setup")
    @patch("fhir2om.cli.cmd_crawl")
    @patch("fhir2om.cli.cmd_enrich")
    @patch("fhir2om.cli.cmd_lineage")
    @patch("fhir2om.cli.cmd_profile_run")
    @patch("fhir2om.cli.cmd_quality_apply")
    @patch("fhir2om.cli.cmd_quality_run")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_all_without_with_profile_keeps_existing_behavior(
        self,
        mock_cmd_quality_validate,
        mock_cmd_quality_run,
        mock_cmd_quality_apply,
        mock_cmd_profile_run,
        mock_cmd_lineage,
        mock_cmd_enrich,
        mock_cmd_crawl,
        mock_cmd_setup,
        mock_load_config,
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(cli, ["all", "--filter-id", "e2e-patient-summary"])

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_setup.assert_called_once_with(cfg)
        mock_cmd_crawl.assert_called_once_with(cfg)
        mock_cmd_enrich.assert_called_once_with(
            cfg, filter_ids=("e2e-patient-summary",)
        )
        mock_cmd_lineage.assert_called_once_with(
            cfg, filter_ids=("e2e-patient-summary",)
        )
        mock_cmd_profile_run.assert_not_called()
        mock_cmd_quality_apply.assert_not_called()
        mock_cmd_quality_run.assert_not_called()
        mock_cmd_quality_validate.assert_not_called()

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_setup")
    @patch("fhir2om.cli.cmd_crawl")
    @patch("fhir2om.cli.cmd_enrich")
    @patch("fhir2om.cli.cmd_lineage")
    @patch("fhir2om.cli.cmd_profile_run")
    @patch("fhir2om.cli.cmd_quality_apply")
    @patch("fhir2om.cli.cmd_quality_run")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_all_with_profile_requires_filter_id(
        self,
        mock_cmd_quality_validate,
        mock_cmd_quality_run,
        mock_cmd_quality_apply,
        mock_cmd_profile_run,
        mock_cmd_lineage,
        mock_cmd_enrich,
        mock_cmd_crawl,
        mock_cmd_setup,
        mock_load_config,
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(cli, ["all", "--with-profile"])

        self.assertNotEqual(0, result.exit_code)
        self.assertIn("requires at least one --filter-id", result.output)
        mock_cmd_setup.assert_not_called()
        mock_cmd_crawl.assert_not_called()
        mock_cmd_enrich.assert_not_called()
        mock_cmd_lineage.assert_not_called()
        mock_cmd_profile_run.assert_not_called()
        mock_cmd_quality_apply.assert_not_called()
        mock_cmd_quality_run.assert_not_called()
        mock_cmd_quality_validate.assert_not_called()

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_setup")
    @patch("fhir2om.cli.cmd_crawl")
    @patch("fhir2om.cli.cmd_enrich")
    @patch("fhir2om.cli.cmd_lineage")
    @patch("fhir2om.cli.cmd_profile_run")
    @patch("fhir2om.cli.cmd_quality_apply")
    @patch("fhir2om.cli.cmd_quality_run")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_all_runs_quality_when_with_quality_is_set(
        self,
        mock_cmd_quality_validate,
        mock_cmd_quality_run,
        mock_cmd_quality_apply,
        mock_cmd_profile_run,
        mock_cmd_lineage,
        mock_cmd_enrich,
        mock_cmd_crawl,
        mock_cmd_setup,
        mock_load_config,
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(
            cli,
            ["all", "--with-quality", "--filter-id", "lab-results"],
        )

        self.assertEqual(0, result.exit_code, result.output)
        mock_cmd_setup.assert_called_once_with(cfg)
        mock_cmd_crawl.assert_called_once_with(cfg)
        mock_cmd_enrich.assert_called_once_with(cfg, filter_ids=("lab-results",))
        mock_cmd_lineage.assert_called_once_with(cfg, filter_ids=("lab-results",))
        mock_cmd_quality_apply.assert_called_once_with(cfg, filter_ids=("lab-results",))
        mock_cmd_quality_run.assert_called_once_with(cfg, filter_ids=("lab-results",))
        mock_cmd_quality_validate.assert_called_once_with(cfg, filter_ids=("lab-results",))
        mock_cmd_profile_run.assert_not_called()

    @patch("fhir2om.cli.load_config")
    @patch("fhir2om.cli.cmd_setup")
    @patch("fhir2om.cli.cmd_crawl")
    @patch("fhir2om.cli.cmd_enrich")
    @patch("fhir2om.cli.cmd_lineage")
    @patch("fhir2om.cli.cmd_profile_run")
    @patch("fhir2om.cli.cmd_quality_apply")
    @patch("fhir2om.cli.cmd_quality_run")
    @patch("fhir2om.cli.cmd_quality_validate")
    def test_all_with_quality_requires_filter_id(
        self,
        mock_cmd_quality_validate,
        mock_cmd_quality_run,
        mock_cmd_quality_apply,
        mock_cmd_profile_run,
        mock_cmd_lineage,
        mock_cmd_enrich,
        mock_cmd_crawl,
        mock_cmd_setup,
        mock_load_config,
    ):
        cfg = object()
        mock_load_config.return_value = cfg
        runner = CliRunner()

        result = runner.invoke(cli, ["all", "--with-quality"])

        self.assertNotEqual(0, result.exit_code)
        self.assertIn("requires at least one --filter-id", result.output)
        mock_cmd_setup.assert_not_called()
        mock_cmd_crawl.assert_not_called()
        mock_cmd_enrich.assert_not_called()
        mock_cmd_lineage.assert_not_called()
        mock_cmd_profile_run.assert_not_called()
        mock_cmd_quality_apply.assert_not_called()
        mock_cmd_quality_run.assert_not_called()
        mock_cmd_quality_validate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
