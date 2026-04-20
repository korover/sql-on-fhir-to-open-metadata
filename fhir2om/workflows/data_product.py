import logging

from fhir2om.app_config import Config
from fhir2om.clients import get_om_client
from fhir2om.workflows.sql_lineage import build_sql_view_column_lineage
from fhir2om.workflows.core import cmd_crawl
from fhir2om.workflows.helpers import (
    build_mapping_subset_config,
    get_om_rest_client,
    get_omop_mappings,
)
from fhir2om.workflows.metadata import cmd_enrich, cmd_lineage

log = logging.getLogger("fhir2om")

COHORT_DOMAIN = "ClinicalResearch"
COHORT_DATA_PRODUCT_NAME = "icu-sepsis-cohort"
COHORT_DISPLAY_NAME = "ICU Sepsis Cohort"
COHORT_DESCRIPTION = (
    "Data product: ICU sepsis patient cohort derived from simplified OMOP CDM views. "
    "Includes patients with sepsis ICD-10 codes (A41.x, R65.2x), hospital visit records, "
    "and key laboratory measurements (Creatinine, White Blood Cells, Lactate, Platelet Count). "
    "Source: MIMIC-IV Clinical Database Demo via SQL-on-FHIR ViewDefinitions -> OMOP CDM."
)

COHORT_COLUMN_DESCRIPTIONS: dict[str, str] = {
    "person_id": "OMOP CDM person identifier (surrogate key from OmopPerson view).",
    "mimic_subject_id": "MIMIC-IV subject_id - original patient identifier in the source system.",
    "gender_source_value": "Patient gender as recorded in the MIMIC source (e.g. 'M', 'F').",
    "birth_datetime": "Patient date of birth (text ISO-8601 from FHIR Patient.birthDate; cast to timestamptz for arithmetic).",
    "visit_occurrence_id": "OMOP CDM visit occurrence identifier (surrogate key from OmopVisitOccurrence view).",
    "hadm_id": "MIMIC-IV hospital admission ID - original encounter identifier in the source system.",
    "visit_start_datetime": "Date and time of hospital admission (text ISO-8601; cast to timestamptz for interval queries).",
    "visit_end_datetime": "Date and time of discharge; NULL if the patient is still admitted (text ISO-8601).",
    "admitted_from_source_value": "Admission source as recorded in MIMIC (e.g. 'EMERGENCY ROOM', 'TRANSFER FROM HOSPITAL').",
    "discharge_to_source_value": "Discharge destination as recorded in MIMIC (e.g. 'HOME', 'SKILLED NURSING FACILITY', 'EXPIRED').",
    "condition_occurrence_id": "OMOP CDM condition occurrence identifier (surrogate key from OmopConditionOccurrence view).",
    "sepsis_icd_codes": "ICD code(s) for sepsis as stored in the runtime OMOP-derived source values.",
    "sepsis_diagnosis": "Human-readable sepsis diagnosis text from the source system (MIMIC ICD description).",
    "measurement_id": "OMOP CDM measurement identifier (surrogate key from OmopMeasurement view); NULL when no matching lab exists.",
    "lab_name": "Lab test display name from MIMIC (one of: Creatinine, White Blood Cells, Lactate, Platelet Count).",
    "measurement_datetime": "Date and time the lab specimen was collected or result was recorded (text ISO-8601).",
    "lab_value": "Numeric lab result value; unit is in lab_unit.",
    "lab_unit": "Unit of measurement for the lab result (e.g. 'mg/dL', 'K/uL', 'mmol/L').",
    "range_low": "Lower bound of the reference (normal) range for the lab measurement.",
    "range_high": "Upper bound of the reference (normal) range for the lab measurement.",
}


def cmd_omop(cfg: Config):
    omop_mappings = get_omop_mappings(cfg)
    if not omop_mappings:
        log.error("No mapping with omop_cohort_sql_file set found in config. Add one and retry.")
        return

    omop_cfg = build_mapping_subset_config(cfg, omop_mappings)

    log.info("=" * 60)
    log.info("OMOP STEP 1/3  crawl omop schema")
    log.info("=" * 60)
    cmd_crawl(omop_cfg)

    log.info("=" * 60)
    log.info("OMOP STEP 2/3  enrich omop tables from ViewDefinitions")
    log.info("=" * 60)
    cmd_enrich(omop_cfg)

    log.info("=" * 60)
    log.info("OMOP STEP 3/3  create FHIR -> omop lineage")
    log.info("=" * 60)
    cmd_lineage(omop_cfg)

    log.info("OMOP import complete.")


def cmd_data_product(cfg: Config):
    import psycopg2
    from metadata.generated.schema.api.lineage.addLineage import AddLineageRequest
    from metadata.generated.schema.entity.data.table import Table
    from metadata.generated.schema.type.entityLineage import (
        ColumnLineage,
        EntitiesEdge,
        LineageDetails,
    )
    from metadata.generated.schema.type.entityReference import EntityReference

    omop_mappings = get_omop_mappings(cfg)
    if not omop_mappings:
        log.error("No mapping with omop_cohort_sql_file set found in config.")
        return
    mapping = omop_mappings[0]

    if not mapping.omop_cohort_sql_file or not mapping.omop_cohort_table:
        log.error("omop_cohort_sql_file and omop_cohort_table must be set in config for the omop mapping.")
        return

    sql_path = mapping.omop_cohort_sql_file
    log.info(f"Executing cohort SQL: {sql_path}")
    with open(sql_path) as f:
        cohort_sql = f.read()

    sql_columns_lineage_by_upstream = build_sql_view_column_lineage(
        sql_text=cohort_sql,
        service_name=mapping.om_service,
        database_name=mapping.om_database,
        schema_name=mapping.om_schema,
        target_table_name=mapping.omop_cohort_table,
    )

    conn = psycopg2.connect(
        host=mapping.connection_host,
        port=mapping.connection_port,
        user=mapping.connection_user,
        password=mapping.connection_password,
        dbname=mapping.om_database,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(cohort_sql)
        conn.commit()
        log.info(f"  Created view: {mapping.om_schema}.{mapping.omop_cohort_table}")
    finally:
        conn.close()

    log.info("Crawling omop schema to register cohort view in OM...")
    omop_cfg = build_mapping_subset_config(cfg, omop_mappings)
    cmd_crawl(omop_cfg, filter_tables=(mapping.omop_cohort_table,))

    rest = get_om_rest_client(cfg)

    cohort_fqn = (
        f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{mapping.omop_cohort_table}"
    )
    cohort_table = rest.get_table_by_fqn(cohort_fqn)
    if cohort_table:
        table_patches = [
            {"op": "add", "path": "/description", "value": COHORT_DESCRIPTION},
            {"op": "add", "path": "/displayName", "value": COHORT_DISPLAY_NAME},
        ]

        om_columns = cohort_table.get("columns", [])
        column_index = {column["name"].lower(): idx for idx, column in enumerate(om_columns)}
        for column_name, column_description in COHORT_COLUMN_DESCRIPTIONS.items():
            idx = column_index.get(column_name.lower())
            if idx is not None:
                table_patches.append(
                    {
                        "op": "add",
                        "path": f"/columns/{idx}/description",
                        "value": column_description,
                    }
                )
            else:
                log.debug(f"  Column '{column_name}' not found in OM table, skipping")

        rest.patch_table(cohort_table["id"], table_patches)
        log.info(f"  Enriched cohort table: {cohort_fqn} ({len(om_columns)} columns)")
    else:
        log.warning(f"  Cohort table not found in OM after crawl: {cohort_fqn}")

    metadata, _ = get_om_client(cfg.openmetadata)
    cohort_entity = metadata.get_by_name(entity=Table, fqn=cohort_fqn)
    if not cohort_entity:
        log.warning(f"  Cohort table not found in OM SDK: {cohort_fqn}")
        return

    upstream_tables = [
        "omopperson",
        "omopvisitoccurrence",
        "omopconditionoccurrence",
        "omopmeasurement",
    ]
    for table_name in upstream_tables:
        upstream_fqn = (
            f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{table_name}"
        )
        upstream_entity = metadata.get_by_name(entity=Table, fqn=upstream_fqn)
        if not upstream_entity:
            log.warning(f"  Upstream table not found, skipping lineage: {upstream_fqn}")
            continue

        raw_columns_lineage = sql_columns_lineage_by_upstream.get(upstream_fqn, [])
        lineage_details = LineageDetails(
            description=f"ICU Sepsis Cohort SQL view joins {table_name} as upstream source"
        )
        if raw_columns_lineage:
            lineage_details.columnsLineage = [
                ColumnLineage(
                    fromColumns=item["fromColumns"],
                    toColumn=item["toColumn"],
                )
                for item in raw_columns_lineage
            ]

        metadata.add_lineage(
            AddLineageRequest(
                edge=EntitiesEdge(
                    fromEntity=EntityReference(id=upstream_entity.id, type="table"),
                    toEntity=EntityReference(id=cohort_entity.id, type="table"),
                    lineageDetails=lineage_details,
                )
            )
        )
        log.info(
            f"  Lineage: omop.{table_name} -> omop.{mapping.omop_cohort_table} "
            f"({len(raw_columns_lineage)} column mappings)"
        )

    domain = rest.ensure_domain(
        COHORT_DOMAIN,
        "Clinical research domain - cohorts and analytical datasets derived from OMOP CDM",
    )
    domain_fqn = domain.get("fullyQualifiedName", COHORT_DOMAIN)

    rest.create_data_product(
        name=COHORT_DATA_PRODUCT_NAME,
        display_name=COHORT_DISPLAY_NAME,
        description=COHORT_DESCRIPTION,
        domain_fqn=domain_fqn,
        asset_fqns=[
            f"{mapping.om_service}.{mapping.om_database}.{mapping.om_schema}.{mapping.omop_cohort_table}"
        ],
    )
    log.info("Data product registration complete.")
