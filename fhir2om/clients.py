import base64
import json
import logging
import time
from typing import Optional

import requests

from fhir2om.app_config import FHIRConfig, OMConfig

log = logging.getLogger("fhir2om")


class FHIRClient:
    """Fetches ViewDefinitions from any FHIR R4 server."""

    def __init__(self, cfg: FHIRConfig):
        self.base_url = cfg.base_url
        self.session = requests.Session()
        self.session.auth = (cfg.username, cfg.password)
        self.session.headers["Accept"] = "application/fhir+json"

    def get_view_definitions(self) -> list:
        url = f"{self.base_url}/fhir/ViewDefinition?_count=200"
        results = []
        while url:
            response = self.session.get(url)
            response.raise_for_status()
            bundle = response.json()
            for entry in bundle.get("entry", []):
                results.append(entry["resource"])
            url = next(
                (
                    link["url"]
                    for link in bundle.get("link", [])
                    if link["relation"] == "next"
                ),
                None,
            )
        log.info(f"Fetched {len(results)} ViewDefinitions from {self.base_url}")
        return results


def get_om_jwt(cfg: OMConfig) -> str:
    encoded_password = base64.b64encode(cfg.password.encode()).decode()
    response = requests.post(
        f"{cfg.host}/api/v1/users/login",
        json={"email": cfg.username, "password": encoded_password},
    )
    response.raise_for_status()
    token = response.json()["accessToken"]
    log.info("Authenticated with OpenMetadata")
    return token


def get_om_client(cfg: OMConfig):
    from metadata.generated.schema.entity.services.connections.metadata.openMetadataConnection import (
        AuthProvider,
        OpenMetadataConnection,
    )
    from metadata.generated.schema.security.client.openMetadataJWTClientConfig import (
        OpenMetadataJWTClientConfig,
    )
    from metadata.ingestion.ometa.ometa_api import OpenMetadata

    jwt = get_om_jwt(cfg)
    server_config = OpenMetadataConnection(
        hostPort=f"{cfg.host}/api",
        authProvider=AuthProvider.openmetadata,
        securityConfig=OpenMetadataJWTClientConfig(jwtToken=jwt),
    )
    return OpenMetadata(server_config), jwt


class OMRestClient:
    """Thin REST wrapper for OM operations that are simpler via HTTP than the SDK."""

    def __init__(self, cfg: OMConfig, jwt: str):
        self.base = f"{cfg.host}/api/v1"
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {jwt}"

    def get_table_by_fqn(self, fqn: str, fields: str = "columns,tags") -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/tables/name/{requests.utils.quote(fqn, safe='')}",
            params={"fields": fields},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def patch_table(self, table_id: str, patches: list):
        response = self.session.patch(
            f"{self.base}/tables/{table_id}",
            data=json.dumps(patches),
            headers={"Content-Type": "application/json-patch+json"},
        )
        response.raise_for_status()
        return response.json()

    def get_latest_table_profile(self, fqn: str) -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/tables/{requests.utils.quote(fqn, safe='')}/tableProfile/latest"
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def ensure_classification(self, name: str, description: str = "") -> dict:
        response = self.session.get(f"{self.base}/classifications/name/{name}")
        if response.status_code == 200:
            return response.json()
        response = self.session.post(
            f"{self.base}/classifications",
            json={"name": name, "description": description},
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        log.info(f"  Created classification: {name}")
        return response.json()

    def ensure_tag(self, classification: str, tag_name: str, description: str = "") -> dict:
        fqn = f"{classification}.{tag_name}"
        response = self.session.get(
            f"{self.base}/tags/name/{requests.utils.quote(fqn, safe='')}",
        )
        if response.status_code == 200:
            return response.json()
        response = self.session.post(
            f"{self.base}/tags",
            json={"name": tag_name, "description": description, "classification": classification},
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        log.info(f"  Created tag: {fqn}")
        return response.json()

    def get_field_type_id(self, type_name: str) -> str:
        response = self.session.get(f"{self.base}/metadata/types/name/{type_name}")
        response.raise_for_status()
        return response.json()["id"]

    def create_data_product(
        self,
        name: str,
        display_name: str,
        description: str,
        domain_fqn: str,
        asset_fqns: list,
    ) -> dict:
        domain_response = self.session.get(
            f"{self.base}/domains/name/{requests.utils.quote(domain_fqn, safe='')}"
        )
        domain_response.raise_for_status()
        domain_entity = domain_response.json()
        domain_ref = {
            "id": domain_entity["id"],
            "type": "domain",
            "fullyQualifiedName": domain_fqn,
        }

        payload = {
            "name": name,
            "displayName": display_name,
            "description": description,
            "domains": [domain_fqn],
        }
        response = self.session.get(
            f"{self.base}/dataProducts/name/{requests.utils.quote(name, safe='')}"
        )
        if response.status_code == 200:
            existing = response.json()
            data_product_id = existing["id"]
            update_response = self.session.patch(
                f"{self.base}/dataProducts/{data_product_id}",
                data=json.dumps(
                    [{"op": "add", "path": "/description", "value": description}]
                ),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if not update_response.ok:
                log.error(
                    f"  Data Product update failed ({update_response.status_code}): "
                    f"{update_response.text[:500]}"
                )
            update_response.raise_for_status()
            data_product = update_response.json()
            log.info(f"  Updated Data Product: {name}")
        else:
            create_response = self.session.post(
                f"{self.base}/dataProducts",
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            if not create_response.ok:
                log.error(
                    f"  Data Product creation failed ({create_response.status_code}): "
                    f"{create_response.text[:500]}"
                )
            create_response.raise_for_status()
            data_product = create_response.json()
            data_product_id = data_product["id"]
            log.info(f"  Created Data Product: {name}")

        data_product_fqn = data_product.get("fullyQualifiedName", name)
        data_product_ref = {
            "id": data_product_id,
            "type": "dataProduct",
            "fullyQualifiedName": data_product_fqn,
        }

        linked = 0
        for fqn in asset_fqns:
            table_response = self.session.get(
                f"{self.base}/tables/name/{requests.utils.quote(fqn, safe='')}",
                params={"fields": "id,domains,dataProducts"},
            )
            if table_response.status_code == 404:
                log.warning(f"  Asset table not found, skipping: {fqn}")
                continue
            table_response.raise_for_status()
            table = table_response.json()
            table_id = table["id"]

            patch_domain = self.session.patch(
                f"{self.base}/tables/{table_id}",
                data=json.dumps(
                    [{"op": "add", "path": "/domains", "value": [domain_ref]}]
                ),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if not patch_domain.ok:
                log.warning(
                    f"  Could not set domain on table {fqn} ({patch_domain.status_code}): "
                    f"{patch_domain.text[:200]}"
                )
                continue

            patch_data_product = self.session.patch(
                f"{self.base}/tables/{table_id}",
                data=json.dumps(
                    [{"op": "add", "path": "/dataProducts", "value": [data_product_ref]}]
                ),
                headers={"Content-Type": "application/json-patch+json"},
            )
            if not patch_data_product.ok:
                log.warning(
                    f"  Could not link {fqn} to data product "
                    f"({patch_data_product.status_code}): {patch_data_product.text[:200]}"
                )
                continue

            log.info(f"  Linked table {fqn} -> Data Product {name}")
            linked += 1

        log.info(f"  Data Product '{name}': {linked}/{len(asset_fqns)} assets linked")
        return data_product

    def ensure_domain(self, name: str, description: str = "") -> dict:
        response = self.session.get(
            f"{self.base}/domains/name/{requests.utils.quote(name, safe='')}"
        )
        if response.status_code == 200:
            return response.json()
        response = self.session.post(
            f"{self.base}/domains",
            json={"name": name, "description": description, "domainType": "Aggregate"},
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        log.info(f"  Created Domain: {name}")
        return response.json()

    def ensure_table_custom_property(
        self,
        prop_name: str,
        prop_type_name: str,
        description: str = "",
    ) -> bool:
        response = self.session.get(f"{self.base}/metadata/types/name/table")
        response.raise_for_status()
        table_type = response.json()

        existing_names = {item["name"] for item in table_type.get("customProperties", [])}
        if prop_name in existing_names:
            return False

        prop_type_id = self.get_field_type_id(prop_type_name)
        response = self.session.put(
            f"{self.base}/metadata/types/{table_type['id']}",
            json={
                "name": prop_name,
                "description": description,
                "propertyType": {"id": prop_type_id, "type": "type"},
            },
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        log.info(f"  Created custom property on Table: {prop_name} ({prop_type_name})")
        return True

    def get_test_definition_by_name(self, name: str) -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/dataQuality/testDefinitions/name/{requests.utils.quote(name, safe='')}"
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def get_test_suite_by_name(self, name: str) -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/dataQuality/testSuites/name/{requests.utils.quote(name, safe='')}"
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def list_test_cases(self, entity_fqn: Optional[str] = None, limit: int = 1000) -> list[dict]:
        response = self.session.get(
            f"{self.base}/dataQuality/testCases",
            params={"limit": limit},
        )
        response.raise_for_status()
        data = response.json().get("data", [])
        if entity_fqn is not None:
            data = [item for item in data if item.get("entityFQN") == entity_fqn]
        return data

    def get_test_case_by_name(self, fqn: str) -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/dataQuality/testCases/name/{requests.utils.quote(fqn, safe='')}"
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def get_test_case(self, test_case_id: str) -> Optional[dict]:
        response = self.session.get(f"{self.base}/dataQuality/testCases/{test_case_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def add_test_case_result(
        self,
        test_case_fqn: str,
        test_case_status: str,
        result: str,
        test_result_value: Optional[list[dict]] = None,
        failed_rows: Optional[int] = None,
        passed_rows: Optional[int] = None,
        sample_data: Optional[str] = None,
    ) -> dict:
        payload = {
            "timestamp": int(time.time() * 1000),
            "testCaseStatus": test_case_status,
            "result": result,
        }
        payload["testResultValue"] = test_result_value or []
        if failed_rows is not None:
            payload["failedRows"] = failed_rows
        if passed_rows is not None:
            payload["passedRows"] = passed_rows
        if sample_data is not None:
            payload["sampleData"] = sample_data
        response = self.session.post(
            f"{self.base}/dataQuality/testCases/testCaseResults/{requests.utils.quote(test_case_fqn, safe='')}",
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def get_test_case_results(self, test_case_fqn: str) -> Optional[dict]:
        response = self.session.get(
            f"{self.base}/dataQuality/testCases/testCaseResults/{requests.utils.quote(test_case_fqn, safe='')}"
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
