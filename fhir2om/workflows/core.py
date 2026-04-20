import logging

from fhir2om.app_config import Config
from fhir2om.clients import get_om_client, get_om_jwt

log = logging.getLogger("fhir2om")


def cmd_setup(cfg: Config):
    from metadata.generated.schema.api.services.createDatabaseService import (
        CreateDatabaseServiceRequest,
    )
    from metadata.generated.schema.entity.services.connections.database.common.basicAuth import (
        BasicAuth,
    )
    from metadata.generated.schema.entity.services.connections.database.customDatabaseConnection import (
        CustomDatabaseConnection,
        CustomDatabaseType,
    )
    from metadata.generated.schema.entity.services.connections.database.postgresConnection import (
        PostgresConnection,
    )
    from metadata.generated.schema.entity.services.databaseService import (
        DatabaseConnection,
        DatabaseServiceType,
    )

    metadata, _ = get_om_client(cfg.openmetadata)

    for mapping in cfg.mappings:
        postgres_service = CreateDatabaseServiceRequest(
            name=mapping.om_service,
            serviceType=DatabaseServiceType.Postgres,
            description=(
                "Aidbox FHIR server PostgreSQL database - contains the `sof` schema "
                "with SQL-on-FHIR materialized views."
            ),
            connection=DatabaseConnection(
                config=PostgresConnection(
                    username=mapping.connection_user,
                    authType=BasicAuth(password=mapping.connection_password),
                    hostPort=f"{mapping.connection_host}:{mapping.connection_port}",
                    database=mapping.om_database,
                )
            ),
        )
        service = metadata.create_or_update(postgres_service)
        log.info(f"Postgres service ready: {service.fullyQualifiedName.root}")

        fhir_service = CreateDatabaseServiceRequest(
            name=mapping.fhir_service,
            serviceType=DatabaseServiceType.CustomDatabase,
            description=(
                "FHIR R4 server (Aidbox). Virtual tables represent FHIR resource types "
                "and serve as lineage upstream nodes for SQL-on-FHIR views. "
                f"Base URL: {mapping.fhir_base_url}"
            ),
            connection=DatabaseConnection(
                config=CustomDatabaseConnection(
                    type=CustomDatabaseType.CustomDatabase,
                    connectionOptions={"fhir_base_url": mapping.fhir_base_url},
                )
            ),
        )
        service = metadata.create_or_update(fhir_service)
        log.info(f"FHIR virtual service ready: {service.fullyQualifiedName.root}")


def cmd_crawl(cfg: Config, filter_tables: tuple = ()):
    from metadata.workflow.metadata import MetadataWorkflow

    jwt = get_om_jwt(cfg.openmetadata)

    for mapping in cfg.mappings:
        log.info(
            f"Crawling {mapping.connection_host}:{mapping.connection_port}"
            f" / {mapping.om_database}.{mapping.om_schema}"
            + (f" (tables: {list(filter_tables)})" if filter_tables else "")
        )

        source_config = {
            "type": "DatabaseMetadata",
            "schemaFilterPattern": {"includes": [mapping.om_schema]},
            "markDeletedTables": not bool(filter_tables),
        }
        if filter_tables:
            source_config["tableFilterPattern"] = {"includes": list(filter_tables)}

        workflow_config = {
            "source": {
                "type": "postgres",
                "serviceName": mapping.om_service,
                "serviceConnection": {
                    "config": {
                        "type": "Postgres",
                        "username": mapping.connection_user,
                        "authType": {"password": mapping.connection_password},
                        "hostPort": f"{mapping.connection_host}:{mapping.connection_port}",
                        "database": mapping.om_database,
                    }
                },
                "sourceConfig": {"config": source_config},
            },
            "sink": {"type": "metadata-rest", "config": {}},
            "workflowConfig": {
                "openMetadataServerConfig": {
                    "hostPort": f"{cfg.openmetadata.host}/api",
                    "authProvider": "openmetadata",
                    "securityConfig": {"jwtToken": jwt},
                }
            },
        }

        workflow = MetadataWorkflow.create(workflow_config)
        workflow.execute()
        workflow.raise_from_status()
        workflow.print_status()
        workflow.stop()
        log.info(f"Crawl complete for {mapping.om_service}.{mapping.om_schema}")
