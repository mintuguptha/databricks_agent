
import json
from pathlib import Path

POLICY_FILE = Path("data/approved_permissions.json")


def evaluate_remediation(resource, required_permission):
    parts = resource.split(".")

    if len(parts) not in (2, 3):
        return {
            "decision": "REJECTED",
            "reason": "Invalid resource format",
            "permission": required_permission,
            "resource": resource
        }

    catalog = parts[0].lower()
    resource_type = "SCHEMA" if len(parts) == 2 else "TABLE"

    if not POLICY_FILE.exists():
        return {
            "decision": "REJECTED",
            "reason": "Permission policy file not found",
            "permission": required_permission,
            "resource": resource
        }

    with POLICY_FILE.open("r", encoding="utf-8") as file:
        policies = json.load(file)

    policy = policies.get(catalog)

    if not policy:
        return {
            "decision": "REJECTED",
            "reason": f"No policy configured for catalog: {catalog}",
            "permission": required_permission,
            "resource": resource
        }

    allowed_permissions = policy.get("allowed_permissions", [])

    if required_permission not in allowed_permissions:
        return {
            "decision": "REJECTED",
            "reason": f"{required_permission} is not allowed by policy",
            "permission": required_permission,
            "resource": resource
        }

    if policy.get("approval_required", True):
        decision = "APPROVAL_REQUIRED"
        reason = "Production permission changes require human approval"
    else:
        decision = "APPROVED"
        reason = "Permission is allowed by policy without additional approval"

    return {
        "decision": decision,
        "reason": reason,
        "permission": required_permission,
        "resource": resource,
        "resource_type": resource_type
    }
