import logging
from typing import Optional

from fhir2om.clients import OMRestClient

log = logging.getLogger("fhir2om")

PHI_CLASSIFICATION = "PII"
DOMAIN_CLASSIFICATION = "FHIRDomain"

VD_CUSTOM_PROPERTIES = [
    ("vd_url", "string", "ViewDefinition canonical URL"),
    ("vd_version", "string", "ViewDefinition version"),
    ("vd_publisher", "string", "ViewDefinition publisher"),
    ("vd_contact", "string", "ViewDefinition contact (name + URL)"),
    ("vd_copyright", "markdown", "ViewDefinition copyright notice"),
    ("vd_resource", "string", "FHIR resource type this view is derived from"),
    ("vd_experimental", "string", "Whether this ViewDefinition is experimental"),
]


def extract_columns(vd: dict) -> list:
    cols = []

    def walk(selects):
        for select in selects:
            cols.extend(select.get("column", []))
            walk(select.get("select", []))

    walk(vd.get("select", []))
    return cols


def get_tag_value(col: dict, tag_name: str) -> Optional[str]:
    for tag in col.get("tag", []):
        if tag["name"] == tag_name:
            return tag["value"]
    return None


def vd_to_om_table_name(vd: dict, overrides: list) -> str:
    vd_id = vd.get("id", "")
    for override in overrides:
        if override.viewdefinition_id == vd_id:
            return override.om_table
    return vd.get("name", vd_id).lower()


def get_viewdefinition_schema(vd: dict) -> Optional[str]:
    for extension in vd.get("extension", []):
        if extension.get("url") != "https://fhir.aidbox.app/fhir/Extension/view-definition":
            continue
        for item in extension.get("extension", []):
            if item.get("url") == "schema":
                return item.get("valueString")
    return None


def ensure_om_tags(rest: OMRestClient, domain_values: set):
    rest.ensure_classification(PHI_CLASSIFICATION, "Personally Identifiable Information")
    rest.ensure_tag(PHI_CLASSIFICATION, "Sensitive", "PHI / sensitive PII data")
    rest.ensure_tag(PHI_CLASSIFICATION, "NonSensitive", "Non-sensitive data")

    rest.ensure_classification(DOMAIN_CLASSIFICATION, "FHIR clinical data domain")
    for domain in sorted(domain_values):
        rest.ensure_tag(DOMAIN_CLASSIFICATION, domain, f"FHIR data domain: {domain}")


def setup_vd_custom_properties(rest: OMRestClient):
    log.info("Ensuring ViewDefinition custom properties on Table entity type...")
    for name, type_name, description in VD_CUSTOM_PROPERTIES:
        created = rest.ensure_table_custom_property(name, type_name, description)
        if not created:
            log.debug(f"  Custom property already exists: {name}")


def build_extension_patch(vd: dict) -> Optional[dict]:
    contact_parts = []
    for contact in vd.get("contact", []):
        name = contact.get("name", "")
        urls = [
            telecom["value"]
            for telecom in contact.get("telecom", [])
            if telecom.get("system") == "url"
        ]
        contact_parts.append(f"{name} ({', '.join(urls)})" if urls else name)

    extension = {}
    if vd.get("url"):
        extension["vd_url"] = vd["url"]
    if vd.get("version"):
        extension["vd_version"] = vd["version"]
    if vd.get("publisher"):
        extension["vd_publisher"] = vd["publisher"]
    if contact_parts:
        extension["vd_contact"] = "; ".join(contact_parts)
    if vd.get("copyright"):
        extension["vd_copyright"] = vd["copyright"]
    if vd.get("resource"):
        extension["vd_resource"] = vd["resource"]
    if "experimental" in vd:
        extension["vd_experimental"] = str(vd["experimental"]).lower()

    if not extension:
        return None
    return {"op": "add", "path": "/extension", "value": extension}


def build_column_patches(vd_columns: list, om_columns: list) -> list:
    patches = []
    column_index = {column["name"].lower(): idx for idx, column in enumerate(om_columns)}

    for vd_col in vd_columns:
        name = vd_col.get("name", "").lower()
        if name not in column_index:
            log.debug(f"    Column '{name}' not in OM table, skipping")
            continue

        idx = column_index[name]
        base_path = f"/columns/{idx}"

        description_parts = []
        if vd_col.get("description"):
            description_parts.append(vd_col["description"])

        metadata_lines = []
        if vd_col.get("path"):
            metadata_lines.append(f"**FHIRPath:** `{vd_col['path']}`")
        fhir_type = vd_col.get("type", "")
        if fhir_type:
            type_short = fhir_type.split("/")[-1]
            metadata_lines.append(f"**FHIR Type:** `{type_short}` ({fhir_type})")
        ansi_type = get_tag_value(vd_col, "ansi/type")
        if ansi_type:
            metadata_lines.append(f"**ANSI SQL Type:** `{ansi_type}`")
        if vd_col.get("collection"):
            metadata_lines.append("**Collection:** `true` (array-valued)")

        if metadata_lines:
            description_parts.append("\n".join(metadata_lines))

        if description_parts:
            patches.append(
                {
                    "op": "add",
                    "path": f"{base_path}/description",
                    "value": "\n\n".join(description_parts),
                }
            )

        tags = []
        if get_tag_value(vd_col, "phi") == "true":
            tags.append(
                {
                    "tagFQN": f"{PHI_CLASSIFICATION}.Sensitive",
                    "source": "Classification",
                    "labelType": "Manual",
                    "state": "Confirmed",
                }
            )
        domain = get_tag_value(vd_col, "domain")
        if domain:
            tags.append(
                {
                    "tagFQN": f"{DOMAIN_CLASSIFICATION}.{domain}",
                    "source": "Classification",
                    "labelType": "Manual",
                    "state": "Confirmed",
                }
            )
        if tags:
            patches.append({"op": "add", "path": f"{base_path}/tags", "value": tags})

    return patches
