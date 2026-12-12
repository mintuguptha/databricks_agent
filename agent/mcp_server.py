import hmac
import logging
import os
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

from .azure_devops_client import AzureDevOpsClient
from .databricks_client import DatabricksClient
from .audit_logger import log_event
from .identity_resolver import resolve_execution_identity
from .permission_checker import check_permission
from .remediation import evaluate_remediation
from .remediation_executor import RemediationExecutor

load_dotenv()

logger = logging.getLogger(__name__)
mcp = FastMCP("databricks-self-healing-tools")
MAX_LOG_CHARS = 30000


def _bounded_log_excerpt(content: str, limit: int) -> str:
    if len(content) <= limit:
        return content
    if limit <= 100:
        return content[-limit:]

    marker = "\n...[log excerpt truncated]...\n"
    available = limit - len(marker)
    head_size = available // 3
    tail_size = available - head_size
    return content[:head_size] + marker + content[-tail_size:]


@mcp.tool()
def azure_devops_get_failed_build_context(build_id: int) -> dict[str, Any]:
    """Fetch a build's summary, timeline, and bounded failed-task logs."""
    client = AzureDevOpsClient()
    build = client.get_build(build_id)
    timeline = client.get_build_timeline(build_id)
    failed_logs = client.get_failed_task_logs(build_id, timeline)
    is_automatic_retry = client.is_automatic_retry(build)

    prioritized_logs = sorted(
        failed_logs,
        key=lambda item: (
            0 if (item.get("record_type") or "").lower() == "task" else 1
        ),
    )
    remaining = MAX_LOG_CHARS
    bounded_logs = []
    for index, failed_log in enumerate(prioritized_logs):
        content = failed_log.get("log_content") or ""
        logs_left = len(prioritized_logs) - index
        budget = remaining // logs_left
        bounded_content = _bounded_log_excerpt(content, budget)
        remaining -= len(bounded_content)
        bounded_logs.append({
            **failed_log,
            "log_content": bounded_content,
        })

    return {
        "build": {
            "id": build.get("id"),
            "build_number": build.get("buildNumber"),
            "status": build.get("status"),
            "result": build.get("result"),
            "definition": (build.get("definition") or {}).get("name"),
            "url": (build.get("_links") or {}).get("web", {}).get("href"),
            "self_heal_retry": is_automatic_retry,
        },
        "timeline": timeline,
        "failed_logs": bounded_logs,
    }


@mcp.tool()
def databricks_check_permission(
    principal: str,
    resource: str,
    permission: str,
) -> dict[str, Any]:
    """Check a principal's permission and required catalog/schema grants."""
    result = check_permission(
        principal,
        resource,
        permission,
        DatabricksClient(),
    )
    return {
        "principal": principal,
        "resource": resource,
        "permission": permission,
        **result,
    }


@mcp.tool()
def databricks_grant_permission(
    principal: str,
    resource: str,
    permission: str,
) -> dict[str, Any]:
    """Grant an allowlisted permission only when local policy auto-approves."""
    identity = resolve_execution_identity({"user": principal})
    if not identity.get("registry_verified"):
        log_event("MCP_PERMISSION_GRANT_BLOCKED", {
            "principal": principal,
            "resource": resource,
            "permission": permission,
            "reason": "Principal is not verified in the identity registry.",
        })
        return {
            "status": "BLOCKED",
            "reason": "Principal is not verified in the identity registry.",
        }

    decision = evaluate_remediation(resource, permission)
    if decision.get("decision") != "APPROVED":
        log_event("MCP_PERMISSION_GRANT_BLOCKED", {
            "principal": principal,
            "resource": resource,
            "permission": permission,
            "policy_decision": decision,
        })
        return {
            "status": decision.get("decision", "REJECTED"),
            "reason": decision.get("reason"),
            "resource": resource,
            "permission": permission,
        }

    approval = {
        "approver": "policy_engine",
        "decision": "APPROVED",
        "user": principal,
        "resource": resource,
        "permission": permission,
        "approval_type": "AUTOMATIC_POLICY_APPROVAL",
    }
    result = RemediationExecutor(DatabricksClient()).execute(approval)
    log_event("MCP_PERMISSION_GRANT_RESULT", {
        "principal": principal,
        "resource": resource,
        "permission": permission,
        "result": result,
    })
    logger.info(
        "Databricks remediation result: principal=%s resource=%s "
        "permission=%s status=%s",
        principal,
        resource,
        permission,
        result.get("status"),
    )
    return result


@mcp.tool()
def azure_devops_queue_retry(build_id: int) -> dict[str, Any]:
    """Queue one guarded retry of a failed Azure DevOps build."""
    build = AzureDevOpsClient().queue_retry_build(build_id)
    return {
        "status": "QUEUED",
        "build_id": build.get("id"),
        "build_number": build.get("buildNumber"),
        "url": (build.get("_links") or {}).get("web", {}).get("href"),
    }


class BearerAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        configured_token = os.getenv("MCP_ACCESS_TOKEN")
        if not configured_token:
            response = JSONResponse(
                {"detail": "MCP_ACCESS_TOKEN is not configured"},
                status_code=503,
            )
            await response(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        authorization = headers.get(b"authorization", b"").decode(
            "latin-1"
        )
        scheme, separator, supplied_token = authorization.partition(" ")
        if (
            not separator
            or scheme.lower() != "bearer"
            or not hmac.compare_digest(supplied_token, configured_token)
        ):
            response = JSONResponse(
                {"detail": "Invalid MCP credentials"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


app = BearerAuthMiddleware(mcp.streamable_http_app())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "agent.mcp_server:app",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8001")),
    )
