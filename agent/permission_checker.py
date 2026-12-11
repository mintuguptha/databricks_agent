
from .databricks_client import DatabricksClient


def check_permission(user, resource, required_permission, client=None):
    if client is None:
        client = DatabricksClient()

    parts = resource.split(".")

    if len(parts) not in (2, 3):
        return {
            "granted": False,
            "reason": "Invalid resource format",
            "missing_prerequisites": []
        }

    grants = client.get_user_permissions(user, resource)

    missing_prerequisites = []

    if "USE CATALOG" not in grants["catalog"]:
        missing_prerequisites.append("USE CATALOG")

    if "USE SCHEMA" not in grants["schema"]:
        missing_prerequisites.append("USE SCHEMA")

    if missing_prerequisites:
        return {
            "granted": False,
            "reason": "Required catalog/schema prerequisites are missing",
            "missing_prerequisites": missing_prerequisites
        }

    if len(parts) == 2:
        target_permissions = grants["schema"]
        level = "SCHEMA"
    else:
        target_permissions = grants["table"]
        level = "TABLE"

    if required_permission not in target_permissions:
        return {
            "granted": False,
            "reason": f"{required_permission} is missing at {level} level",
            "missing_prerequisites": []
        }

    return {
        "granted": True,
        "reason": "All required permissions exist",
        "missing_prerequisites": []
    }
