import logging
import os

from fhir2om.app_config import Config
from fhir2om.clients import FHIRClient, OMRestClient, get_om_client

log = logging.getLogger("fhir2om")


def get_generated_output_dir() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "generated")


def get_om_rest_client(cfg: Config) -> OMRestClient:
    _, jwt = get_om_client(cfg.openmetadata)
    return OMRestClient(cfg.openmetadata, jwt)


def get_om_sdk_and_rest_client(cfg: Config):
    metadata, jwt = get_om_client(cfg.openmetadata)
    rest = OMRestClient(cfg.openmetadata, jwt)
    return metadata, rest


def load_view_definitions(cfg: Config, filter_ids: tuple = ()) -> list[dict]:
    fhir = FHIRClient(cfg.fhir)
    view_definitions = fhir.get_view_definitions()
    if filter_ids:
        view_definitions = [vd for vd in view_definitions if vd.get("id") in filter_ids]
        log.info(f"Filtered to {len(view_definitions)} ViewDefinition(s): {list(filter_ids)}")
    return view_definitions


def get_omop_mappings(cfg: Config) -> list:
    return [mapping for mapping in cfg.mappings if mapping.omop_cohort_sql_file is not None]


def build_mapping_subset_config(cfg: Config, mappings: list) -> Config:
    return Config(
        fhir=cfg.fhir,
        openmetadata=cfg.openmetadata,
        mappings=mappings,
        profiling=cfg.profiling,
    )
