
def analyze_pipeline_timeline(timeline):
    records = timeline.get("records", [])

    failures = []

    for record in records:
        if record.get("result") != "failed":
            continue

        issues = record.get("issues") or []

        for issue in issues:
            if issue.get("type") == "error":
                failures.append({
                    "job": record.get("name"),
                    "error_message": issue.get("message")
                })

    if not failures:
        return {
            "status": "NO_FAILURE_DETAILS",
            "failures": []
        }

    message = " ".join(
        item["error_message"] for item in failures
    ).lower()

    if "no hosted parallelism" in message:
        error_type = "PIPELINE_INFRASTRUCTURE_ISSUE"
    elif any(term in message for term in [
        "permission denied",
        "insufficient privileges",
        "access denied"
    ]):
        error_type = "PERMISSION_ISSUE"
    else:
        error_type = "UNKNOWN_PIPELINE_FAILURE"

    recommendations = {
        "PIPELINE_INFRASTRUCTURE_ISSUE":
            "Check Azure DevOps parallel job availability and request free hosted parallelism if eligible.",

        "PERMISSION_ISSUE":
            "Validate the executing identity and its permissions on the target resource.",

        "UNKNOWN_PIPELINE_FAILURE":
            "Inspect the failed task logs and escalate for investigation."
    }

    return {
        "status": "FAILED",
        "error_type": error_type,
        "root_cause": failures[0]["error_message"],
        "recommended_action": recommendations.get(
            error_type,
            "Investigate the pipeline failure."
        ),
        "failures": failures
    }
