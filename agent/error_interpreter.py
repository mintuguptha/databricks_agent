
import re
import os
import json
from .llm_provider import GroqLLMProvider

class MockLLMProvider:

    def generate_diagnosis(self, log_content):

        log = log_content.upper()

        result = {
            "error_type": "UNKNOWN",
            "user": None,
            "resource": None,
            "missing_permission": None,
            "root_cause": "Unable to identify the deployment failure.",
            "recommended_action": "Investigate the deployment logs.",
            "confidence": 0.30
        }

        # 1. Permission failures
        if any(term in log for term in [
            "PERMISSION_DENIED",
            "INSUFFICIENT_PRIVILEGES",
            "ACCESS_DENIED",
            "PERMISSION DENIED"
        ]):

            result.update({
                "error_type": "PERMISSION_ISSUE",
                "root_cause": (
                    "The executing identity may not have "
                    "sufficient privileges on the target resource."
                ),
                "recommended_action": (
                    "Inspect the executing identity and "
                    "validate its resource permissions."
                ),
                "confidence": 0.95
            })

            # Extract execution identity from Databricks error
            user = re.search(
                r"(?:Principal|User)\s+['\"]([^'\"]+)['\"]",
                log_content,
                re.IGNORECASE
            )

            # Extract catalog/schema/table resource
            resource = re.search(
                r"on\s+(?:schema|table|catalog)\s+['\"]([^'\"]+)['\"]",
                log_content,
                re.IGNORECASE
            )

            # Extract missing permission
            permission = re.search(
                r"does not have\s+([A-Z_ ]+?)"
                r"(?:\s+privilege)?\s+on\s+"
                r"(?:schema|table|catalog)",
                log_content,
                re.IGNORECASE
            )

            if user:
                result["user"] = user.group(1).strip()

            if resource:
                result["resource"] = resource.group(1).strip()

            if permission:
                result["missing_permission"] = (
                    " ".join(permission.group(1).upper().split())
                )

        # 2. SQL syntax failures
        elif any(term in log for term in [
            "PARSE_SYNTAX_ERROR",
            "SYNTAX ERROR",
            "SQL COMPILATION ERROR"
        ]):

            result.update({
                "error_type": "SQL_SYNTAX_ISSUE",
                "root_cause": (
                    "The SQL statement contains invalid syntax."
                ),
                "recommended_action": (
                    "Review the SQL statement and correct its syntax."
                ),
                "confidence": 0.95
            })

        # 3. Missing table or view
        elif any(term in log for term in [
            "TABLE_OR_VIEW_NOT_FOUND",
            "TABLE NOT FOUND",
            "OBJECT DOES NOT EXIST"
        ]):

            result.update({
                "error_type": "RESOURCE_NOT_FOUND",
                "root_cause": (
                    "The referenced table, view or resource "
                    "could not be found."
                ),
                "recommended_action": (
                    "Check the catalog, schema, object name "
                    "and deployment order."
                ),
                "confidence": 0.90
            })

        # 4. Pipeline infrastructure failures
        elif any(term in log for term in [
            "NO HOSTED PARALLELISM",
            "NO AGENTS FOUND",
            "NO AGENT FOUND",
            "AGENT POOL",
            "HOSTED AGENT",
            "AGENT REQUEST TIMED OUT",
            "JOB CANCELED"
        ]):

            result.update({
                "error_type": "PIPELINE_INFRASTRUCTURE_ISSUE",
                "root_cause": (
                    "The pipeline could not obtain or use "
                    "the required execution infrastructure."
                ),
                "recommended_action": (
                    "Check agent pool availability, hosted parallelism, "
                    "agent connectivity and job configuration."
                ),
                "confidence": 0.95
            })

        # 5. Application deployment failures
        elif any(term in log for term in [
            "DEPLOYMENT FAILED",
            "WEB APP DEPLOYMENT FAILED",
            "APPLICATION STARTUP FAILED",
            "CONTAINER FAILED TO START",
            "IMAGEPULLBACKOFF",
            "ERR_IMAGEPULL",
            "HTTP 500",
            "APPLICATION ERROR"
        ]):

            result.update({
                "error_type": "APPLICATION_DEPLOYMENT_ISSUE",
                "root_cause": (
                    "The application deployment or startup process failed."
                ),
                "recommended_action": (
                    "Inspect deployment logs, application configuration, "
                    "container image and runtime health."
                ),
                "confidence": 0.85
            })

        return result


class AzureOpenAIProvider:

    def __init__(self):

        from openai import AzureOpenAI

        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        api_key = os.getenv("AZURE_OPENAI_API_KEY")
        api_version = os.getenv("AZURE_OPENAI_API_VERSION")
        self.deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT")

        if not all([endpoint, api_key, api_version, self.deployment]):
            raise ValueError(
                "Missing Azure OpenAI configuration in .env"
            )

        self.client = AzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=api_version
        )

    def generate_diagnosis(self, log_content):

        prompt = f"""
You are a DevOps failure diagnosis assistant.

Analyze the following pipeline failure logs.

Classify the failure into one of these categories:
- PERMISSION_ISSUE
- SQL_SYNTAX_ISSUE
- RESOURCE_NOT_FOUND
- PIPELINE_INFRASTRUCTURE_ISSUE
- APPLICATION_DEPLOYMENT_ISSUE
- UNKNOWN

Return ONLY valid JSON with these fields:
{{
    "error_type": "",
    "user": null,
    "resource": null,
    "missing_permission": null,
    "root_cause": "",
    "recommended_action": "",
    "confidence": 0.0
}}

Do not invent a user, resource or permission.
Confidence must be a heuristic score between 0 and 1.

Pipeline logs:
{log_content[:30000]}
"""

        response = self.client.chat.completions.create(
            model=self.deployment,
            messages=[
                {
                    "role": "system",
                    "content": "You are an expert DevOps failure analyst."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0
        )

        content = response.choices[0].message.content

        diagnosis = json.loads(content)

        required_fields = [
            "error_type",
            "user",
            "resource",
            "missing_permission",
            "root_cause",
            "recommended_action",
            "confidence"
        ]

        for field in required_fields:
            if field not in diagnosis:
                raise ValueError(
                    f"LLM response missing field: {field}"
                )

        return diagnosis


class ErrorInterpreter:

    def __init__(self, provider=None):

        self.fallback_provider = MockLLMProvider()

        self.provider_name = os.getenv(
            "LLM_PROVIDER", "mock"
        ).lower()

        if provider:
            self.provider = provider

        elif self.provider_name == "groq":
            self.provider = GroqLLMProvider()

        elif self.provider_name == "azure_openai":
            self.provider = AzureOpenAIProvider()

        else:
            self.provider = self.fallback_provider

    def interpret(self, log_content):

        try:
            diagnosis = self.provider.generate_diagnosis(
                log_content
            )

            # Normalize provider-specific error classifications.
            error_type = diagnosis.get("error_type", "UNKNOWN")

            if error_type in [
                "PERMISSION_DENIED",
                "INSUFFICIENT_PRIVILEGES",
                "ACCESS_DENIED"
            ]:
                diagnosis["error_type"] = "PERMISSION_ISSUE"

            # Validate required output fields.
            required_fields = [
                "error_type",
                "user",
                "resource",
                "missing_permission",
                "root_cause",
                "recommended_action",
                "confidence"
            ]

            for field in required_fields:
                if field not in diagnosis:
                    raise ValueError(
                        f"Diagnosis missing field: {field}"
                    )

            confidence = diagnosis["confidence"]

            if not isinstance(confidence, (int, float)):
                raise ValueError("Invalid confidence value")

            if not 0 <= confidence <= 1:
                raise ValueError("Confidence must be between 0 and 1")

            return diagnosis

        except Exception as error:

            print(
                f"[WARN] {self.provider_name} diagnosis failed: "
                f"{error}"
            )

            print("[INFO] Falling back to MockLLMProvider")

            return self.fallback_provider.generate_diagnosis(
                log_content
            )
