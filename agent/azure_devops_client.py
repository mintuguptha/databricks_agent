
import os
import requests

from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth


load_dotenv()


class AzureDevOpsClient:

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
