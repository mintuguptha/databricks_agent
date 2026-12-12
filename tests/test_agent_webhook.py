import asyncio

from fastapi.testclient import TestClient

from agent import webhook


def test_failed_build_hook_queues_analysis(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_USERNAME", "hook-user")
    monkeypatch.setenv("WEBHOOK_PASSWORD", "hook-password")
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "analyses.sqlite3"))

    processed = []
    monkeypatch.setattr(
        webhook,
        "_process_analysis",
        lambda analysis_id, build_id: processed.append((analysis_id, build_id)),
    )

    with TestClient(webhook.app) as client:
        response = client.post(
            "/hooks/azure-devops",
            auth=("hook-user", "hook-password"),
            headers={
                "X-VSS-DeliveryId": "delivery-1",
                "X-VSS-SubscriptionId": "subscription-1",
            },
            json={
                "eventType": "build.complete",
                "resource": {"id": 123, "result": "failed"},
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert body["accepted"] is True
    assert body["status"] == "queued"
    assert len(processed) == 1
    assert processed[0][1] == 123


def test_duplicate_failed_build_hook_is_not_queued_twice(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("WEBHOOK_USERNAME", "hook-user")
    monkeypatch.setenv("WEBHOOK_PASSWORD", "hook-password")
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "analyses.sqlite3"))

    processed = []
    monkeypatch.setattr(
        webhook,
        "_process_analysis",
        lambda analysis_id, build_id: processed.append((analysis_id, build_id)),
    )
    payload = {
        "eventType": "build.complete",
        "resource": {"id": 123, "result": "failed"},
    }

    with TestClient(webhook.app) as client:
        first = client.post(
            "/hooks/azure-devops",
            auth=("hook-user", "hook-password"),
            headers={"X-VSS-DeliveryId": "delivery-1"},
            json=payload,
        )
        second = client.post(
            "/hooks/azure-devops",
            auth=("hook-user", "hook-password"),
            headers={"X-VSS-DeliveryId": "delivery-1"},
            json=payload,
        )

    assert first.status_code == second.status_code == 202
    assert second.json()["duplicate"] is True
    assert len(processed) == 1


def test_non_failure_event_is_ignored(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_USERNAME", "hook-user")
    monkeypatch.setenv("WEBHOOK_PASSWORD", "hook-password")
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "analyses.sqlite3"))

    with TestClient(webhook.app) as client:
        response = client.post(
            "/hooks/azure-devops",
            auth=("hook-user", "hook-password"),
            json={
                "eventType": "build.complete",
                "resource": {"id": 123, "result": "succeeded"},
            },
        )

    assert response.status_code == 202
    assert response.json() == {
        "accepted": False,
        "reason": "build_not_failed",
    }


def test_hook_requires_basic_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_USERNAME", "hook-user")
    monkeypatch.setenv("WEBHOOK_PASSWORD", "hook-password")
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "analyses.sqlite3"))

    with TestClient(webhook.app) as client:
        response = client.post(
            "/hooks/azure-devops",
            json={
                "eventType": "build.complete",
                "resource": {"id": 123, "result": "failed"},
            },
        )

    assert response.status_code == 401


def test_agent_uses_mcp_tools_for_diagnosis_and_permission_check(monkeypatch):
    calls = []
    permission_checks = 0

    async def fake_call_mcp_tool(tool_name, arguments):
        nonlocal permission_checks
        calls.append((tool_name, arguments))
        if tool_name == "azure_devops_get_failed_build_context":
            return {
                "build": {"id": 123, "result": "failed"},
                "timeline": {
                    "records": [{
                        "name": "deploy",
                        "issues": [{
                            "type": "error",
                            "message": "PERMISSION_DENIED",
                        }],
                    }],
                },
                "failed_logs": [{
                    "task_name": "run sql",
                    "log_content": "PERMISSION_DENIED",
                }],
            }
        if tool_name == "databricks_check_permission":
            permission_checks += 1
            return {"granted": permission_checks > 1}
        if tool_name == "databricks_grant_permission":
            return {"status": "SUCCESS"}
        if tool_name == "azure_devops_queue_retry":
            return {"status": "QUEUED", "build_id": 456}
        raise AssertionError(f"Unexpected MCP tool: {tool_name}")

    monkeypatch.setattr(webhook, "call_mcp_tool", fake_call_mcp_tool)
    monkeypatch.setattr(
        webhook,
        "_diagnose",
        lambda _text: {
            "error_type": "PERMISSION_ISSUE",
            "user": "svc@example.com",
            "resource": "catalog.schema",
            "missing_permission": "USE SCHEMA",
            "root_cause": "Missing schema permission.",
            "recommended_action": "Review the principal's grants.",
            "confidence": 0.9,
        },
    )

    result = asyncio.run(webhook._analyze_build_failure(123))

    assert [call[0] for call in calls] == [
        "azure_devops_get_failed_build_context",
        "databricks_check_permission",
        "databricks_grant_permission",
        "databricks_check_permission",
        "azure_devops_queue_retry",
    ]
    assert calls[1][1] == {
        "principal": "svc@example.com",
        "resource": "catalog.schema",
        "permission": "USE SCHEMA",
    }
    assert result["databricks_permission_check"] == {"granted": True}
    assert result["pipeline_analysis"]["failure_count"] == 2
    assert result["remediation"]["status"] == "SUCCESS"
    assert result["pipeline_retry"]["build_id"] == 456


def test_pipeline_failure_overrides_llm_no_error_response(monkeypatch):
    async def fake_call_mcp_tool(tool_name, _arguments):
        assert tool_name == "azure_devops_get_failed_build_context"
        return {
            "build": {"id": 123, "result": "failed"},
            "timeline": {
                "records": [{
                    "name": "deploy",
                    "issues": [{
                        "type": "error",
                        "message": "Deployment step failed.",
                    }],
                }],
            },
            "failed_logs": [],
        }

    monkeypatch.setattr(webhook, "call_mcp_tool", fake_call_mcp_tool)
    monkeypatch.setattr(
        webhook,
        "_diagnose",
        lambda _text: {
            "error_type": "NoError",
            "user": None,
            "resource": None,
            "missing_permission": None,
            "root_cause": "No error detected in logs.",
            "recommended_action": "No action required.",
            "confidence": 1.0,
        },
    )

    result = asyncio.run(webhook._analyze_build_failure(123))

    assert result["diagnosis"]["error_type"] == "UNKNOWN_PIPELINE_FAILURE"
    assert result["diagnosis"]["root_cause"] == "Deployment step failed."
    assert result["diagnosis"]["recommended_action"] == (
        "Inspect the failed task logs and investigate the root cause."
    )
    assert result["diagnosis"]["confidence"] == 0.0
    assert result["databricks_permission_check"] is None


def test_no_error_llm_response_uses_deterministic_permission_details(
    monkeypatch,
):
    class FakeInterpreter:
        def interpret(self, _error_text):
            return {
                "error_type": "NoError",
                "user": None,
                "resource": None,
                "missing_permission": None,
                "root_cause": "No error detected in logs.",
                "recommended_action": "No action required.",
                "confidence": 1.0,
            }

    monkeypatch.setattr(webhook, "ErrorInterpreter", FakeInterpreter)

    diagnosis = webhook._diagnose(
        "PERMISSION_DENIED: Principal 'svc@example.com' does not have "
        "CREATE TABLE on Schema 'catalog.schema'."
    )

    assert diagnosis["error_type"] == "PERMISSION_ISSUE"
    assert diagnosis["user"] == "svc@example.com"
    assert diagnosis["resource"] == "catalog.schema"
    assert diagnosis["missing_permission"] == "CREATE TABLE"


def test_existing_permission_changes_recommendation_to_investigate(monkeypatch):
    async def fake_call_mcp_tool(tool_name, _arguments):
        if tool_name == "azure_devops_get_failed_build_context":
            return {
                "build": {"id": 123, "result": "failed"},
                "timeline": {
                    "records": [{
                        "name": "deploy",
                        "issues": [{
                            "type": "error",
                            "message": "PERMISSION_DENIED",
                        }],
                    }],
                },
                "failed_logs": [],
            }
        if tool_name == "databricks_check_permission":
            return {"granted": True}
        if tool_name == "azure_devops_queue_retry":
            return {"status": "QUEUED", "build_id": 124}
        raise AssertionError(f"Unexpected MCP tool: {tool_name}")

    monkeypatch.setattr(webhook, "call_mcp_tool", fake_call_mcp_tool)
    monkeypatch.setattr(
        webhook,
        "_diagnose",
        lambda _text: {
            "error_type": "PERMISSION_ISSUE",
            "user": "svc@example.com",
            "resource": "catalog.schema",
            "missing_permission": "CREATE TABLE",
            "root_cause": "The principal lacks CREATE TABLE.",
            "recommended_action": "Grant CREATE TABLE.",
            "confidence": 0.95,
        },
    )

    result = asyncio.run(webhook._analyze_build_failure(123))

    assert result["databricks_permission_check"]["granted"] is True
    assert "currently granted" in result["diagnosis"]["root_cause"]
    assert "do not grant" in result["diagnosis"]["recommended_action"].lower()
