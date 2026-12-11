import re
from pathlib import Path


def analyze_log(log_content: str) -> dict:
    """
    Analyze deployment logs and identify the failure category,
    affected identity, resource and missing permission.
    """

    result = {
        "status": "UNKNOWN",
        "error_type": "UNKNOWN",
        "user": None,
        "resource": None,
        "missing_permission": None,
        "error_message": None,
    }

    log = log_content

    if "PERMISSION_DENIED" in log:

        result["status"] = "FAILED"
        result["error_type"] = "PERMISSION_ISSUE"

        user = re.search(
            r"User '([^']+)'", log
        )

        permission = re.search(
             r"(?:does not have|missing)\s+"
            r"([A-Z_ ]+?)\s+privilege",
            log,
            re.IGNORECASE
        )

        resource = re.search(
            r"privilege on (?:schema|table|catalog)\s+"
            r"'([^']+)'",
            log,
            re.IGNORECASE
        )

        if user:
            result["user"] = user.group(1)

        if permission:
            result["missing_permission"] = (
                permission.group(1).upper()
            )

        if resource:
            result["resource"] = resource.group(1)

    elif "PARSE_SYNTAX_ERROR" in log:

        result["status"] = "FAILED"
        result["error_type"] = "SQL_SYNTAX_ISSUE"

    if result["status"] == "FAILED":
        error_lines = [
            line.strip()
            for line in log.splitlines()
            if "ERROR" in line
        ]

        if error_lines:
            result["error_message"] = error_lines[0]

    return result


def analyze_log_file(file_path: str) -> dict:

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Log file not found: {file_path}"
        )

    content = path.read_text(encoding="utf-8")

    return analyze_log(content)
