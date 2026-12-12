
import json
import os
import requests
import time

from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth


load_dotenv()


class AzureDevOpsClient:

    @staticmethod
    def is_automatic_retry(build):
        template_parameters = build.get("templateParameters")
        if not isinstance(template_parameters, dict):
            template_parameters = {}

        parameters = build.get("parameters")
        if isinstance(parameters, str):
            try:
                parameters = json.loads(parameters)
            except json.JSONDecodeError:
                parameters = {}
        if not isinstance(parameters, dict):
            parameters = {}

        nested_template_parameters = parameters.get("templateParameters")
        if not isinstance(nested_template_parameters, dict):
            nested_template_parameters = {}

        retry_value = (
            template_parameters.get("selfHealRetry")
            or parameters.get("selfHealRetry")
            or nested_template_parameters.get("selfHealRetry")
        )
        return (
            retry_value is True
            or str(retry_value).strip().lower() == "true"
        )

    def __init__(self):
        self.organization = os.getenv("AZDO_ORG")
        self.project = os.getenv("AZDO_PROJECT")
        self.pat = os.getenv("AZDO_PAT")

        if not all([
            self.organization,
            self.project,
            self.pat
        ]):
            raise ValueError(
                "Missing Azure DevOps configuration in .env"
            )

        self.base_url = (
            f"https://dev.azure.com/"
            f"{self.organization}/{self.project}/_apis"
        )

        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth("", self.pat)

    def get_recent_builds(self, top=10):

        url = f"{self.base_url}/build/builds"

        params = {
            "api-version": "7.1",
            "$top": top
        }

        response = self.session.get(
            url,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        return data.get("value", [])

    def get_build_logs(self, build_id):
        url = f"{self.base_url}/build/builds/{build_id}/logs"
        params = {"api-version": "7.1"}

        response = self.session.get(url, params=params, timeout=30)
        response.raise_for_status()

        return response.json().get("value", [])

    def get_log_content(self, build_id, log_id):
        url = (
            f"{self.base_url}/build/builds/"
            f"{build_id}/logs/{log_id}"
        )
        params = {"api-version": "7.1"}

        response = self.session.get(url, params=params, timeout=30)
        response.raise_for_status()

        return response.text

    def get_build_timeline(self, build_id):
        url = (
            f"{self.base_url}/build/builds/"
            f"{build_id}/timeline"
        )

        params = {"api-version": "7.1"}

        response = self.session.get(
            url,
            params=params,
            timeout=30
        )
        response.raise_for_status()

        return response.json()

    def get_failed_task_logs(self, build_id, timeline):
        records = timeline.get("records", [])
        failed_logs = []

        for record in records:
            result = (record.get("result") or "").lower()
            issues = record.get("issues") or []

            has_error = any(
                issue.get("type") == "error"
                for issue in issues
            )

            if result != "failed" and not has_error:
                continue

            log_info = record.get("log") or {}
            log_id = log_info.get("id")
            log_content = None

            if log_id:
                try:
                    log_content = self.get_log_content(
                        build_id, log_id
                    )
                except requests.RequestException as error:
                    log_content = f"Unable to fetch log: {error}"

            failed_logs.append({
                "task_name": record.get("name"),
                "record_type": record.get("type"),
                "result": result,
                "log_id": log_id,
                "issues": issues,
                "log_content": log_content
            })

        return failed_logs

    def get_build(self, build_id):

        url = f"{self.base_url}/build/builds/{build_id}"
        params = {"api-version": "7.1"}

        response = self.session.get(
            url,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        return response.json()

    def queue_retry_build(self, original_build_id):

        # Retrieve original build details
        original = self.get_build(original_build_id)

        status = (original.get("status") or "").lower()
        result = (original.get("result") or "").lower()
        completed_failure = status == "completed" and result == "failed"

        in_progress_failure = False
        if status == "inprogress":
            timeline = self.get_build_timeline(original_build_id)
            in_progress_failure = any(
                (record.get("result") or "").lower() == "failed"
                for record in timeline.get("records", [])
            )

        if not (completed_failure or in_progress_failure):
            raise ValueError(
                "Retry requires a completed failed build or an in-progress "
                "build with a failed timeline record."
            )

        definition_id = original.get("definition", {}).get("id")
        source_branch = original.get("sourceBranch")
        source_version = original.get("sourceVersion")

        if not definition_id or not source_branch:
            raise ValueError(
                "Original build is missing pipeline definition or source branch."
            )

        # Reuse the same pipeline and commit
        payload = {
            "definition": {
                "id": definition_id
            },
            "sourceBranch": source_branch,
        }

        if source_version:
            payload["sourceVersion"] = source_version

        # Preserve pipeline parameters when present
        if original.get("parameters"):
            payload["parameters"] = original["parameters"]

        template_parameters = original.get("templateParameters") or {}

        if not isinstance(template_parameters, dict):
            raise ValueError(
                "Original build template parameters are not an object."
            )

        if self.is_automatic_retry(original):
            raise ValueError(
                "Automatic retry limit reached for this build."
            )

        payload["templateParameters"] = {
            **template_parameters,
            "selfHealRetry": True
        }

        url = f"{self.base_url}/build/builds"
        params = {"api-version": "7.1"}

        response = self.session.post(
            url,
            params=params,
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        return response.json()

    def wait_for_build(
        self,
        build_id,
        timeout_seconds=900,
        poll_interval=15
    ):

        start_time = time.time()

        while time.time() - start_time < timeout_seconds:

            build = self.get_build(build_id)

            status = (build.get("status") or "").lower()
            result = (build.get("result") or "").lower()

            print(
                f"Build {build_id} | "
                f"Status: {status} | Result: {result or 'PENDING'}"
            )

            if status == "completed":

                return {
                    "status": "COMPLETED",
                    "result": result.upper(),
                    "build_id": build_id,
                    "build_url": build.get("_links", {})
                                      .get("web", {})
                                      .get("href")
                }

            time.sleep(poll_interval)

        return {
            "status": "TIMED_OUT",
            "result": None,
            "build_id": build_id,
            "build_url": None
        }
