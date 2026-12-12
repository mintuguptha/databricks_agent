from agent import mcp_server


def test_azure_devops_tool_returns_bounded_failure_logs(monkeypatch):
    class FakeAzureDevOpsClient:
        @staticmethod
        def is_automatic_retry(_build):
            return False

        def get_build(self, build_id):
            return {
                "id": build_id,
                "buildNumber": "build-123",
                "status": "completed",
                "result": "failed",
                "definition": {"name": "deploy"},
            }

        def get_build_timeline(self, build_id):
            return {"records": [{"name": "deploy"}]}

        def get_failed_task_logs(self, build_id, timeline):
            return [{
                "task_name": "run sql",
                "record_type": "Task",
                "log_content": "x" * (mcp_server.MAX_LOG_CHARS + 100),
            }]

    monkeypatch.setattr(
        mcp_server,
        "AzureDevOpsClient",
        FakeAzureDevOpsClient,
    )

    context = mcp_server.azure_devops_get_failed_build_context(123)

    assert context["build"]["id"] == 123
    assert context["build"]["definition"] == "deploy"
    assert len(context["failed_logs"][0]["log_content"]) == (
        mcp_server.MAX_LOG_CHARS
    )


def test_azure_devops_tool_preserves_failure_at_log_tail(monkeypatch):
    class FakeAzureDevOpsClient:
        @staticmethod
        def is_automatic_retry(_build):
            return False

        def get_build(self, build_id):
            return {"id": build_id}

        def get_build_timeline(self, build_id):
            return {"records": []}

        def get_failed_task_logs(self, build_id, timeline):
            return [
                {
                    "task_name": "Deploy",
                    "record_type": "Job",
                    "log_content": "job output " * 20000,
                },
                {
                    "task_name": "run sql",
                    "record_type": "Task",
                    "log_content": (
                        "task output " * 5000
                        + "\nPERMISSION_DENIED: CREATE TABLE"
                    ),
                },
            ]

    monkeypatch.setattr(
        mcp_server,
        "AzureDevOpsClient",
        FakeAzureDevOpsClient,
    )

    context = mcp_server.azure_devops_get_failed_build_context(123)

    assert context["failed_logs"][0]["record_type"] == "Task"
    assert "PERMISSION_DENIED: CREATE TABLE" in (
        context["failed_logs"][0]["log_content"]
    )
    assert sum(
        len(item["log_content"])
        for item in context["failed_logs"]
    ) <= mcp_server.MAX_LOG_CHARS


def test_databricks_tool_only_checks_permission(monkeypatch):
    calls = []

    class FakeDatabricksClient:
        def get_user_permissions(self, principal, resource):
            calls.append((principal, resource))
            return {
                "catalog": ["USE CATALOG"],
                "schema": ["USE SCHEMA"],
                "table": [],
            }

    monkeypatch.setattr(
        mcp_server,
        "DatabricksClient",
        FakeDatabricksClient,
    )

    result = mcp_server.databricks_check_permission(
        "svc@example.com",
        "catalog.schema",
        "USE SCHEMA",
    )

    assert calls == [("svc@example.com", "catalog.schema")]
    assert result["granted"] is True
    assert result["missing_prerequisites"] == []


def test_databricks_grant_tool_requires_policy_approval(monkeypatch):
    monkeypatch.setattr(
        mcp_server,
        "resolve_execution_identity",
        lambda _diagnosis: {"registry_verified": True},
    )
    monkeypatch.setattr(
        mcp_server,
        "evaluate_remediation",
        lambda _resource, _permission: {
            "decision": "APPROVAL_REQUIRED",
            "reason": "Human approval is required.",
        },
    )
    monkeypatch.setattr(mcp_server, "log_event", lambda *_args: None)

    result = mcp_server.databricks_grant_permission(
        "svc@example.com",
        "catalog.schema",
        "CREATE TABLE",
    )

    assert result["status"] == "APPROVAL_REQUIRED"


def test_databricks_grant_tool_executes_policy_approved_permission(monkeypatch):
    executed = []

    class FakeDatabricksClient:
        pass

    class FakeRemediationExecutor:
        def __init__(self, client):
            assert isinstance(client, FakeDatabricksClient)

        def execute(self, approval):
            executed.append(approval)
            return {"status": "SUCCESS"}

    monkeypatch.setattr(
        mcp_server,
        "resolve_execution_identity",
        lambda _diagnosis: {"registry_verified": True},
    )
    monkeypatch.setattr(
        mcp_server,
        "evaluate_remediation",
        lambda _resource, _permission: {"decision": "APPROVED"},
    )
    monkeypatch.setattr(
        mcp_server,
        "DatabricksClient",
        FakeDatabricksClient,
    )
    monkeypatch.setattr(
        mcp_server,
        "RemediationExecutor",
        FakeRemediationExecutor,
    )
    monkeypatch.setattr(mcp_server, "log_event", lambda *_args: None)

    result = mcp_server.databricks_grant_permission(
        "svc@example.com",
        "catalog.schema",
        "CREATE TABLE",
    )

    assert result["status"] == "SUCCESS"
    assert executed[0]["approval_type"] == "AUTOMATIC_POLICY_APPROVAL"
