
def resolve_execution_identity(diagnosis):

    user = diagnosis.get("user")

    if not user:
        return {
            "status": "UNRESOLVED",
            "identity": None,
            "identity_source": None,
            "message": (
                "Execution identity could not be extracted "
                "from the failure logs."
            )
        }

    return {
        "status": "IDENTIFIED_FROM_ERROR_LOG",
        "identity": user,
        "identity_source": "DATABRICKS_ERROR_LOG",
        "message": (
            "Identity extracted from the identity "
            "reported in the Databricks error."
        )
    }
