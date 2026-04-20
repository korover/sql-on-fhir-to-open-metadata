import logging
import sys
from pathlib import Path

import click

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fhir2om.app_config import load_config
from fhir2om.commands import (
    cmd_crawl,
    cmd_data_product,
    cmd_enrich,
    cmd_lineage,
    cmd_omop,
    cmd_quality_apply,
    cmd_profile_config,
    cmd_profile_run,
    cmd_profile_validate,
    cmd_quality_plan,
    cmd_quality_run,
    cmd_quality_validate,
    cmd_setup,
)

log = logging.getLogger("fhir2om")


@click.group()
@click.option("--config", "-c", default="config.yaml", show_default=True, help="Path to config YAML file")
@click.option("--verbose", "-v", is_flag=True, help="Enable debug logging")
@click.pass_context
def cli(ctx, config, verbose):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        stream=sys.stdout,
    )
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config)


@cli.command()
@click.pass_context
def setup(ctx):
    """Create OM services: Postgres Database Service + FHIR virtual service."""
    cmd_setup(ctx.obj["config"])


@cli.command()
@click.option(
    "--filter-table",
    multiple=True,
    metavar="NAME",
    help="Only crawl this table name (repeatable). Default: all tables in schema.",
)
@click.pass_context
def crawl(ctx, filter_table):
    """Run local Postgres metadata ingestion - discovers sof.* views in OM."""
    cmd_crawl(ctx.obj["config"], filter_tables=filter_table)


@cli.command()
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only process this ViewDefinition ID (repeatable). Default: all.",
)
@click.pass_context
def enrich(ctx, filter_id):
    """Fetch ViewDefinitions from FHIR server and patch OM table/column metadata."""
    cmd_enrich(ctx.obj["config"], filter_ids=filter_id)


@cli.command()
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only process this ViewDefinition ID (repeatable). Default: all.",
)
@click.pass_context
def lineage(ctx, filter_id):
    """Create FHIR virtual tables and lineage edges (FHIR resource -> sof view)."""
    cmd_lineage(ctx.obj["config"], filter_ids=filter_id)


@cli.command("all")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only process this ViewDefinition ID (repeatable). Default: all.",
)
@click.option(
    "--with-profile",
    is_flag=True,
    help="After setup/crawl/enrich/lineage, also run profiling for the filtered ViewDefinitions.",
)
@click.option(
    "--with-quality",
    is_flag=True,
    help="After setup/crawl/enrich/lineage, also create, run, and validate semantic quality tests for the filtered ViewDefinitions.",
)
@click.pass_context
def run_all(ctx, filter_id, with_profile, with_quality):
    """Run setup -> crawl -> enrich -> lineage, optionally followed by profiling."""
    cfg = ctx.obj["config"]
    if (with_profile or with_quality) and not filter_id:
        raise click.ClickException(
            "all with --with-profile and/or --with-quality requires at least one --filter-id to avoid running across every mapped schema by accident."
        )

    log.info("=" * 60)
    total_steps = 4
    if with_profile:
        total_steps += 1
    if with_quality:
        total_steps += 3

    current_step = 1
    log.info(f"STEP 1/{total_steps}  setup")
    log.info("=" * 60)
    cmd_setup(cfg)

    current_step += 1
    log.info("=" * 60)
    log.info(f"STEP {current_step}/{total_steps}  crawl")
    log.info("=" * 60)
    cmd_crawl(cfg)

    current_step += 1
    log.info("=" * 60)
    log.info(f"STEP {current_step}/{total_steps}  enrich")
    log.info("=" * 60)
    cmd_enrich(cfg, filter_ids=filter_id)

    current_step += 1
    log.info("=" * 60)
    log.info(f"STEP {current_step}/{total_steps}  lineage")
    log.info("=" * 60)
    cmd_lineage(cfg, filter_ids=filter_id)

    if with_profile:
        current_step += 1
        log.info("=" * 60)
        log.info(f"STEP {current_step}/{total_steps}  profile-run")
        log.info("=" * 60)
        cmd_profile_run(cfg, filter_ids=filter_id)

    if with_quality:
        current_step += 1
        log.info("=" * 60)
        log.info(f"STEP {current_step}/{total_steps}  quality-apply")
        log.info("=" * 60)
        cmd_quality_apply(cfg, filter_ids=filter_id)

        current_step += 1
        log.info("=" * 60)
        log.info(f"STEP {current_step}/{total_steps}  quality-run")
        log.info("=" * 60)
        cmd_quality_run(cfg, filter_ids=filter_id)

        current_step += 1
        log.info("=" * 60)
        log.info(f"STEP {current_step}/{total_steps}  quality-validate")
        log.info("=" * 60)
        cmd_quality_validate(cfg, filter_ids=filter_id)

    log.info("Done.")


@cli.command("omop")
@click.pass_context
def run_omop(ctx):
    """Crawl omop schema, enrich OMOP tables from ViewDefinitions, and create FHIR -> omop lineage."""
    cmd_omop(ctx.obj["config"])


@cli.command("data-product")
@click.pass_context
def run_data_product(ctx):
    """Create omop.icu_sepsis_cohort SQL view and register it as an OM Data Product with lineage."""
    cmd_data_product(ctx.obj["config"])


@cli.command("profile-config")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only include this ViewDefinition ID in generated profiler config (repeatable).",
)
@click.option(
    "--filter-table",
    multiple=True,
    metavar="NAME",
    help="Only include this OM table name in generated profiler config (repeatable).",
)
@click.pass_context
def run_profile_config(ctx, filter_id, filter_table):
    """Generate OpenMetadata profiler workflow YAML from repo config and mappings."""
    cmd_profile_config(ctx.obj["config"], filter_ids=filter_id, filter_tables=filter_table)


@cli.command("profile-validate")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only validate profiling for this ViewDefinition ID (repeatable).",
)
@click.option(
    "--filter-table",
    multiple=True,
    metavar="NAME",
    help="Only validate profiling for this OM table name (repeatable).",
)
@click.pass_context
def run_profile_validate(ctx, filter_id, filter_table):
    """Validate whether latest table and column profile data is present in OpenMetadata."""
    cmd_profile_validate(ctx.obj["config"], filter_ids=filter_id, filter_tables=filter_table)


@cli.command("profile-run")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only profile this ViewDefinition ID (repeatable).",
)
@click.option(
    "--filter-table",
    multiple=True,
    metavar="NAME",
    help="Only profile this OM table name (repeatable).",
)
@click.pass_context
def run_profile_run(ctx, filter_id, filter_table):
    """Generate profiler config, run metadata profile, then validate profile results."""
    cmd_profile_run(ctx.obj["config"], filter_ids=filter_id, filter_tables=filter_table)


@cli.command("quality-plan")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only generate semantic quality rules for this ViewDefinition ID (repeatable).",
)
@click.pass_context
def run_quality_plan(ctx, filter_id):
    """Generate artifact-only semantic quality rule candidates from ViewDefinitions."""
    cmd_quality_plan(ctx.obj["config"], filter_ids=filter_id)


@cli.command("quality-apply")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only upload semantic quality rules for this ViewDefinition ID (repeatable).",
)
@click.pass_context
def run_quality_apply(ctx, filter_id):
    """Create or update OpenMetadata semantic quality test definitions, suites, and test cases."""
    cmd_quality_apply(ctx.obj["config"], filter_ids=filter_id)


@cli.command("quality-validate")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only validate semantic quality assets for this ViewDefinition ID (repeatable).",
)
@click.pass_context
def run_quality_validate(ctx, filter_id):
    """Validate generated semantic quality assets in OpenMetadata using REST readback."""
    cmd_quality_validate(ctx.obj["config"], filter_ids=filter_id)


@cli.command("quality-run")
@click.option(
    "--filter-id",
    multiple=True,
    metavar="ID",
    help="Only execute semantic quality tests for this ViewDefinition ID (repeatable).",
)
@click.pass_context
def run_quality_run(ctx, filter_id):
    """Execute generated semantic quality SQL locally and publish test results to OpenMetadata."""
    cmd_quality_run(ctx.obj["config"], filter_ids=filter_id)


if __name__ == "__main__":
    cli()
