import logging

from fhir2om.app_config import Config
from fhir2om.workflows.column_lineage import (
    build_column_lineage,
    get_virtual_columns_for_viewdefinitions,
    write_lineage_artifacts,
)
from fhir2om.viewdefs.utils import (
    build_column_patches,
    build_extension_patch,
    ensure_om_tags,
    extract_columns,
    get_tag_value,
    get_viewdefinition_schema,
    setup_vd_custom_properties,
    vd_to_om_table_name,
)
from fhir2om.workflows.helpers import (
    get_generated_output_dir,
    get_om_sdk_and_rest_client,
    get_om_rest_client,
    load_view_definitions,
)

log = logging.getLogger("fhir2om")


def cmd_enrich(cfg: Config, filter_ids: tuple = ()):
    rest = get_om_rest_client(cfg)
    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)

    for mapping in cfg.mappings:
        all_domains = set()
        for vd in view_definitions:
            for col in extract_columns(vd):
                domain = get_tag_value(col, "domain")
                if domain:
                    all_domains.add(domain)

        log.info(f"Ensuring OM tags (domains: {sorted(all_domains)})")
        ensure_om_tags(rest, all_domains)
        setup_vd_custom_properties(rest)

        for vd in view_definitions:
            vd_id = vd.get("id", "?")
            table_name = vd_to_om_table_name(vd, mapping.table_overrides)
            fqn = f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"

            table = rest.get_table_by_fqn(fqn)
            if not table:
                log.warning(f"Table not found in OM: {fqn}  (run 'crawl' first)")
                continue

            log.info(f"Enriching [{vd_id}] -> {fqn}")
            patches = []

            if vd.get("description"):
                patches.append({"op": "add", "path": "/description", "value": vd["description"]})
            if vd.get("title"):
                patches.append({"op": "add", "path": "/displayName", "value": vd["title"]})
            if vd.get("url"):
                patches.append({"op": "add", "path": "/sourceUrl", "value": vd["url"]})

            extension_patch = build_extension_patch(vd)
            if extension_patch:
                patches.append(extension_patch)

            column_patches = build_column_patches(extract_columns(vd), table.get("columns", []))
            patches.extend(column_patches)

            if patches:
                rest.patch_table(table["id"], patches)
                log.info(
                    f"  Applied {len(patches)} patches "
                    f"({len(column_patches)} column, {len(patches) - len(column_patches)} table-level)"
                )
            else:
                log.info("  Nothing to patch")


def ensure_fhir_database(metadata, fhir_service: str, fhir_base_url: str):
    from metadata.generated.schema.api.data.createDatabase import CreateDatabaseRequest
    from metadata.generated.schema.api.data.createDatabaseSchema import (
        CreateDatabaseSchemaRequest,
    )

    database = metadata.create_or_update(
        CreateDatabaseRequest(
            name="fhir",
            service=fhir_service,
            description=f"FHIR R4 resources - {fhir_base_url}",
        )
    )
    schema = metadata.create_or_update(
        CreateDatabaseSchemaRequest(
            name="resources",
            database=database.fullyQualifiedName.root,
            description="FHIR R4 resource types (virtual - metadata only)",
        )
    )
    return database, schema


def ensure_fhir_virtual_table(
    metadata,
    schema_fqn: str,
    resource_type: str,
    fhir_base_url: str,
    virtual_column_defs: list[dict],
):
    from metadata.generated.schema.api.data.createTable import CreateTableRequest
    from metadata.generated.schema.entity.data.table import Column, DataType, TableType

    virtual_columns = [
        Column(
            name=col["name"],
            dataType=DataType.STRING,
            description=(
                "Virtual FHIR source field for lineage. Canonical path: "
                f"`{col['canonical_path']}`. {col['description']}"
            ),
        )
        for col in virtual_column_defs
    ]

    return metadata.create_or_update(
        CreateTableRequest(
            name=resource_type,
            databaseSchema=schema_fqn,
            tableType=TableType.External,
            description=(
                f"FHIR R4 **{resource_type}** resource type. "
                "This is a virtual entity representing the upstream FHIR source. "
                f"Endpoint: {fhir_base_url}/fhir/{resource_type}"
            ),
            columns=virtual_columns,
        )
    )


def cmd_lineage(cfg: Config, filter_ids: tuple = ()):
    from metadata.generated.schema.api.lineage.addLineage import AddLineageRequest
    from metadata.generated.schema.entity.data.table import Table
    from metadata.generated.schema.type.entityLineage import (
        ColumnLineage,
        EntitiesEdge,
        LineageDetails,
    )
    from metadata.generated.schema.type.entityReference import EntityReference

    metadata, rest = get_om_sdk_and_rest_client(cfg)
    lineage_manifests = []
    view_definitions = load_view_definitions(cfg, filter_ids=filter_ids)

    virtual_columns_by_resource = get_virtual_columns_for_viewdefinitions(view_definitions)
    fhir_schema_cache = {}
    fhir_table_cache = {}

    for vd in view_definitions:
        vd_id = vd.get("id", "?")
        resource_type = vd.get("resource")
        if not resource_type:
            log.warning(f"ViewDefinition '{vd_id}' has no 'resource' field - skipping lineage")
            continue

        matched = False
        vd_schema = get_viewdefinition_schema(vd)

        for mapping in cfg.mappings:
            if vd_schema and vd_schema != mapping.om_schema:
                continue

            table_name = vd_to_om_table_name(vd, mapping.table_overrides)
            target_fqn = (
                f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"
            )

            target_table = metadata.get_by_name(entity=Table, fqn=target_fqn)
            if not target_table:
                continue

            target_table_rest = rest.get_table_by_fqn(target_fqn)
            if not target_table_rest:
                continue

            schema_cache_key = (mapping.fhir_service, mapping.fhir_base_url)
            if schema_cache_key not in fhir_schema_cache:
                _, fhir_schema = ensure_fhir_database(
                    metadata, mapping.fhir_service, mapping.fhir_base_url
                )
                fhir_schema_cache[schema_cache_key] = fhir_schema.fullyQualifiedName.root
            fhir_schema_fqn = fhir_schema_cache[schema_cache_key]

            table_cache_key = (fhir_schema_fqn, resource_type)
            if table_cache_key not in fhir_table_cache:
                fhir_table_cache[table_cache_key] = ensure_fhir_virtual_table(
                    metadata,
                    fhir_schema_fqn,
                    resource_type,
                    mapping.fhir_base_url,
                    virtual_columns_by_resource.get(resource_type, []),
                )
            fhir_table = fhir_table_cache[table_cache_key]
            fhir_table_fqn = fhir_table.fullyQualifiedName.root

            lineage_details = LineageDetails(
                description=f"SQL-on-FHIR ViewDefinition `{vd_id}` ({vd.get('url', 'no url')})"
            )

            target_column_names = [col["name"] for col in target_table_rest.get("columns", [])]
            raw_columns_lineage, manifest = build_column_lineage(
                vd=vd,
                target_fqn=target_fqn,
                target_column_names=target_column_names,
                fhir_table_fqn=fhir_table_fqn,
            )
            lineage_manifests.append(manifest)

            if raw_columns_lineage:
                lineage_details.columnsLineage = [
                    ColumnLineage(
                        fromColumns=item["fromColumns"],
                        toColumn=item["toColumn"],
                    )
                    for item in raw_columns_lineage
                ]
                unresolved_count = sum(
                    1 for item in manifest["columns"] if not item.get("from_columns")
                )
                log.info(
                    f"Column lineage prepared for {vd_id}: "
                    f"{len(raw_columns_lineage)} mapped column(s), {unresolved_count} unresolved"
                )
            else:
                log.warning(f"No column lineage mappings produced for {vd_id}")

            metadata.add_lineage(
                AddLineageRequest(
                    edge=EntitiesEdge(
                        fromEntity=EntityReference(id=fhir_table.id, type="table"),
                        toEntity=EntityReference(id=target_table.id, type="table"),
                        lineageDetails=lineage_details,
                    )
                )
            )
            log.info(f"Lineage: {resource_type} -> {table_name}  (ViewDefinition: {vd_id})")
            matched = True
            break

        if not matched:
            preferred_schema = f" in schema '{vd_schema}'" if vd_schema else ""
            log.warning(
                f"Target table not found in OM for ViewDefinition '{vd_id}'{preferred_schema} "
                "(run 'crawl' first)"
            )

    if lineage_manifests:
        output_dir = get_generated_output_dir()
        manifest_path, summary_path, summary = write_lineage_artifacts(
            lineage_manifests, output_dir
        )
        log.info(
            f"Column lineage artifacts written: {manifest_path}, {summary_path} "
            f"(coverage={summary['coverage_percent']}%)"
        )
