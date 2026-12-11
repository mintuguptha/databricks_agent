
import json
from pathlib import Path


def resolve_execution_identity(diagnosis):

    identity = diagnosis.get("user")

    if not identity:
        return {
            "status": "UNRESOLVED",
            "identity": None,
            "principal_type": None,
            "registry_verified": False,
            "message": "No execution identity found in error logs."
        }

    registry_path = Path("data/identities.json")

    if not registry_path.exists():
        return {
            "status": "UNRESOLVED",
            "identity": identity,
            "principal_type": None,
            "registry_verified": False,
            "message": "Identity registry not found."
        }

    with registry_path.open("r", encoding="utf-8") as file:
        registry = json.load(file)

    principal_type = None

    for category in ["users", "service_principals", "groups"]:
        identities = registry.get(category, [])

        if identity.lower() in [item.lower() for item in identities]:
            principal_type = category.upper()
            break

    if not principal_type:
        return {
            "status": "UNRESOLVED",
            "identity": identity,
            "principal_type": None,
            "registry_verified": False,
            "message": "Identity not found in the local registry."
        }

    return {
        "status": "IDENTIFIED_FROM_ERROR_LOG",
        "identity": identity,
        "principal_type": principal_type,
        "registry_verified": True,
        "identity_source": "LOCAL_IDENTITY_REGISTRY",
        "message": f"Identity verified as {principal_type} in local registry."
    }
