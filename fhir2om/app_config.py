from dataclasses import dataclass, field
from typing import Optional

import yaml


@dataclass
class FHIRConfig:
    base_url: str
    username: str
    password: str


@dataclass
class OMConfig:
    host: str
    username: str
    password: str


@dataclass
class TableOverride:
    viewdefinition_id: str
    om_table: str


@dataclass
class FilterPatternConfig:
    includes: list = field(default_factory=list)
    excludes: list = field(default_factory=list)


@dataclass
class ProfilingConfig:
    enabled: bool = True
    include_views: bool = True
    use_fqn_for_filtering: bool = True
    compute_metrics: bool = True
    compute_table_metrics: bool = True
    compute_column_metrics: bool = True
    profile_sample_type: str = "PERCENTAGE"
    profile_sample: Optional[float] = None
    randomized_sample: bool = True
    sample_data_count: int = 50
    thread_count: int = 5
    timeout_seconds: int = 43200
    database_filter_pattern: FilterPatternConfig = field(default_factory=FilterPatternConfig)
    schema_filter_pattern: FilterPatternConfig = field(default_factory=FilterPatternConfig)
    table_filter_pattern: FilterPatternConfig = field(default_factory=FilterPatternConfig)


@dataclass
class MappingConfig:
    om_service: str
    om_database: str
    om_schema: str
    connection_host: str
    connection_port: int
    connection_user: str
    connection_password: str
    fhir_service: str
    fhir_base_url: str
    table_overrides: list = field(default_factory=list)
    omop_cohort_sql_file: Optional[str] = None
    omop_cohort_table: Optional[str] = None


@dataclass
class Config:
    fhir: FHIRConfig
    openmetadata: OMConfig
    mappings: list
    profiling: ProfilingConfig


def load_filter_pattern(raw: Optional[dict]) -> FilterPatternConfig:
    raw = raw or {}
    return FilterPatternConfig(
        includes=list(raw.get("includes", []) or []),
        excludes=list(raw.get("excludes", []) or []),
    )


def load_config(path: str) -> Config:
    with open(path) as f:
        raw = yaml.safe_load(f)

    fhir_raw = raw["fhir"]
    om_raw = raw["openmetadata"]
    profiling_raw = raw.get("profiling", {})
    normalized_fhir_base_url = fhir_raw["base_url"].rstrip("/")

    mappings = []
    for mapping in raw.get("mappings", []):
        connection = mapping.get("connection", {})
        overrides = [TableOverride(**item) for item in mapping.get("table_overrides", [])]
        mappings.append(
            MappingConfig(
                om_service=mapping["om_service"],
                om_database=mapping["om_database"],
                om_schema=mapping["om_schema"],
                connection_host=connection.get("host", "localhost"),
                connection_port=int(connection.get("port", 5432)),
                connection_user=connection.get("user", "postgres"),
                connection_password=connection.get("password", ""),
                fhir_service=mapping["fhir_service"],
                fhir_base_url=mapping.get("fhir_base_url", normalized_fhir_base_url).rstrip("/"),
                table_overrides=overrides,
                omop_cohort_sql_file=mapping.get("omop_cohort_sql_file"),
                omop_cohort_table=mapping.get("omop_cohort_table"),
            )
        )

    return Config(
        fhir=FHIRConfig(
            base_url=normalized_fhir_base_url,
            username=fhir_raw["auth"]["username"],
            password=fhir_raw["auth"]["password"],
        ),
        openmetadata=OMConfig(
            host=om_raw["host"].rstrip("/"),
            username=om_raw["auth"]["username"],
            password=om_raw["auth"]["password"],
        ),
        mappings=mappings,
        profiling=ProfilingConfig(
            enabled=profiling_raw.get("enabled", True),
            include_views=profiling_raw.get("include_views", True),
            use_fqn_for_filtering=profiling_raw.get("use_fqn_for_filtering", True),
            compute_metrics=profiling_raw.get("compute_metrics", True),
            compute_table_metrics=profiling_raw.get("compute_table_metrics", True),
            compute_column_metrics=profiling_raw.get("compute_column_metrics", True),
            profile_sample_type=profiling_raw.get("profile_sample_type", "PERCENTAGE"),
            profile_sample=profiling_raw.get("profile_sample"),
            randomized_sample=profiling_raw.get("randomized_sample", True),
            sample_data_count=int(profiling_raw.get("sample_data_count", 50)),
            thread_count=int(profiling_raw.get("thread_count", 5)),
            timeout_seconds=int(profiling_raw.get("timeout_seconds", 43200)),
            database_filter_pattern=load_filter_pattern(
                profiling_raw.get("database_filter_pattern")
            ),
            schema_filter_pattern=load_filter_pattern(
                profiling_raw.get("schema_filter_pattern")
            ),
            table_filter_pattern=load_filter_pattern(
                profiling_raw.get("table_filter_pattern")
            ),
        ),
    )
