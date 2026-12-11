
def analyze_pipeline_timeline(timeline, failed_logs=None):
    records = timeline.get("records", [])
    failed_logs = failed_logs or []

    failures = []

    # Extract errors from timeline issues
    for record in records:
        issues = record.get("issues") or []

        for issue in issues:
            if (issue.get("type") or "").lower() == "error":
                failures.append({
                    "job": record.get("name"),
                    "error_message": issue.get("message") or ""
                })

    # Extract errors from actual failed task logs
    for log in failed_logs:
        content = log.get("log_content") or ""

        if not content:
            continue

        # Keep the relevant error context
        lines = content.splitlines()

        error_lines = [
            line for line in lines
            if any(term in line.lower() for term in [
                "permission_denied",
                "permission denied",
                "insufficient privileges",
                "access denied",
                "serveroperationerror",
                "##[error]"
            ])
        ]

        if error_lines:
            error_message = "\n".join(error_lines[-10:])
        else:
            error_message = content[-3000:]

        failures.append({
            "job": log.get("task_name"),
            "error_message": error_message
        })

    if not failures:
        return {
            "status": "NO_FAILURE_DETAILS",
            "error_type": None,
            "failures": []
        }

    message = " ".join(
        item["error_message"] for item in failures
    ).lower()

    if "no hosted parallelism" in message:
        error_type = "PIPELINE_INFRASTRUCTURE_ISSUE"

    elif any(term in message for term in [
        "permission_denied",
        "permission denied",
        "insufficient privileges",
        "access denied"
    ]):
        error_type = "PERMISSION_ISSUE"

    else:
        error_type = "UNKNOWN_PIPELINE_FAILURE"

    recommendations = {
        "PIPELINE_INFRASTRUCTURE_ISSUE":
            "Check Azure DevOps parallel job availability.",

        "PERMISSION_ISSUE":
            "Validate the executing identity and its permissions on the target resource.",

        "UNKNOWN_PIPELINE_FAILURE":
            "Inspect the failed task logs and investigate the root cause."
    }

    return {
        "status": "FAILED",
        "error_type": error_type,
        "root_cause": failures[0]["error_message"],
        "recommended_action": recommendations[error_type],
        "failures": failures
    }
