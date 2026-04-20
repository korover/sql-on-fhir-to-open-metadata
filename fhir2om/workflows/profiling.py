import logging
import subprocess

import click

from fhir2om.app_config import Config
from fhir2om.clients import get_om_client
from fhir2om.workflows.profiling_support import (
    build_profile_validation_summary,
    resolve_profile_targets,
    write_profile_validation_artifacts,
    write_profiler_configs,
)
from fhir2om.workflows.helpers import (
    get_generated_output_dir,
    get_om_rest_client,
    load_view_definitions,
)

log = logging.getLogger("fhir2om")


def cmd_profile_config(cfg: Config, filter_ids: tuple = (), filter_tables: tuple = ()):
    if not cfg.profiling.enabled:
        log.warning("Profiling is disabled in config.")
        return

    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)
    _, jwt = get_om_client(cfg.openmetadata)
    rest = get_om_rest_client(cfg)

    targets = resolve_profile_targets(
        cfg=cfg,
        view_definitions=view_definitions,
        rest=rest,
        filter_ids=filter_ids,
        filter_tables=filter_tables,
    )

    output_dir = get_generated_output_dir()
    generated_files, summary_path, summary = write_profiler_configs(
        cfg=cfg,
        profiling_cfg=cfg.profiling,
        jwt_token=jwt,
        targets=targets,
        output_dir=output_dir,
    )
    for generated_file in generated_files:
        log.info(f"Profiler workflow config written: {generated_file}")
    log.info(
        f"Profiler workflow summary written: {summary_path} "
        f"({summary['workflow_count']} workflow(s), {summary['target_count']} explicit target(s))"
    )


def cmd_profile_validate(cfg: Config, filter_ids: tuple = (), filter_tables: tuple = ()):
    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)
    rest = get_om_rest_client(cfg)

    targets = resolve_profile_targets(
        cfg=cfg,
        view_definitions=view_definitions,
        rest=rest,
        filter_ids=filter_ids,
        filter_tables=filter_tables,
    )

    if not filter_ids and not filter_tables:
        targets = [target for target in targets if target.table_name != "*"]

    summary = build_profile_validation_summary(rest=rest, targets=targets)
    output_dir = get_generated_output_dir()
    detail_path, summary_path, compact_summary = write_profile_validation_artifacts(
        summary=summary,
        output_dir=output_dir,
    )
    log.info(
        f"Profile validation artifacts written: {detail_path}, {summary_path} "
        f"(profiled tables={compact_summary['profiled_table_count']}/{compact_summary['table_count']})"
    )


def cmd_profile_run(cfg: Config, filter_ids: tuple = (), filter_tables: tuple = ()):
    if not cfg.profiling.enabled:
        log.warning("Profiling is disabled in config.")
        return

    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)
    _, jwt = get_om_client(cfg.openmetadata)
    rest = get_om_rest_client(cfg)

    targets = resolve_profile_targets(
        cfg=cfg,
        view_definitions=view_definitions,
        rest=rest,
        filter_ids=filter_ids,
        filter_tables=filter_tables,
    )

    explicit_targets = [target for target in targets if target.table_name != "*"]
    if not explicit_targets:
        log.error(
            "profile-run requires explicit targets. "
            "Pass --filter-id or --filter-table to avoid profiling every mapped schema by accident."
        )
        return

    output_dir = get_generated_output_dir()
    generated_files, summary_path, summary = write_profiler_configs(
        cfg=cfg,
        profiling_cfg=cfg.profiling,
        jwt_token=jwt,
        targets=targets,
        output_dir=output_dir,
    )
    log.info(
        f"Prepared {summary['workflow_count']} profiler workflow(s) for "
        f"{summary['target_count']} explicit target(s): {summary_path}"
    )

    for generated_file in generated_files:
        log.info(f"Running profiler workflow: {generated_file}")
        result = subprocess.run(
            ["metadata", "profile", "-c", generated_file],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.stdout:
            log.info(result.stdout.strip())
        if result.returncode != 0:
            if result.stderr:
                log.error(result.stderr.strip())
            raise click.ClickException(
                f"Profiler workflow failed with exit code {result.returncode}: {generated_file}"
            )
        if result.stderr:
            log.warning(result.stderr.strip())

    cmd_profile_validate(cfg, filter_ids=filter_ids, filter_tables=filter_tables)
