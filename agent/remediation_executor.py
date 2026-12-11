
class RemediationExecutor:

    BLOCKED_PERMISSIONS = {
        "ALL PRIVILEGES",
        "OWNERSHIP",
        "MANAGE"
    }

    ALLOWED_PERMISSIONS = {
        "CREATE TABLE",
        "SELECT",
        "MODIFY",
        "USE CATALOG",
        "USE SCHEMA"
    }

    def __init__(self, client):
        self.client = client

    def execute(self, approval):

        # 1. Validate approval
        if approval.get("decision") != "APPROVED":
            return {
                "status": "REJECTED",
                "message": "Approval not received."
            }

        user = approval.get("user")
        resource = approval.get("resource")
        permission = approval.get("permission")

        # 2. Validate request
        if not all([user, resource, permission]):
            return {
                "status": "REJECTED",
                "message": "Incomplete remediation request."
            }

        permission = permission.strip().upper()

        # 3. Block dangerous permissions
        if permission in self.BLOCKED_PERMISSIONS:
            return {
                "status": "REJECTED",
                "message": f"Blocked permission: {permission}"
            }

        # 4. Enforce allowlist
        if permission not in self.ALLOWED_PERMISSIONS:
            return {
                "status": "REJECTED",
                "message": f"Permission not allowlisted: {permission}"
            }

        # 5. Validate resource
        parts = resource.split(".")

        if len(parts) not in (2, 3) or any(
            not part.strip() for part in parts
        ):
            return {
                "status": "REJECTED",
                "message": "Invalid resource format."
            }

        # 6. Validate approval context
        if not approval.get("approver"):
            return {
                "status": "REJECTED",
                "message": "Approver information is missing."
            }

        # 7. Execute REAL Databricks grant
        try:
            self.client.grant_permission(
                user,
                resource,
                permission
            )

            return {
                "status": "SUCCESS",
                "message": "Real Unity Catalog permission grant executed.",
                "change": {
                    "user": user,
                    "resource": resource,
                    "permission": permission,
                    "status": "APPLIED",
                    "target": "DATABRICKS_UNITY_CATALOG"
                }
            }

        except Exception as error:
            return {
                "status": "FAILED",
                "message": str(error),
                "change": {
                    "user": user,
                    "resource": resource,
                    "permission": permission,
                    "status": "FAILED"
                }
            }
