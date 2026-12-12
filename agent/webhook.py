import asyncio
import hmac
import json
import logging
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .error_interpreter import ErrorInterpreter, MockLLMProvider
from .mcp_client import call_mcp_tool
from .pipeline_analyzer import analyze_pipeline_timeline

load_dotenv()

logger = logging.getLogger(__name__)
basic_auth = HTTPBasic(auto_error=False)


def _database_path() -> Path:
    return Path(os.getenv(
        "AGENT_DATABASE_PATH",
        "data/agent_analyses.sqlite3",
    ))


def _connect_database() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def _initialize_database() -> None:
    with _connect_database() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS analyses (
                id TEXT PRIMARY KEY,
                event_key TEXT NOT NULL UNIQUE,
                build_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _initialize_database()
    yield


app = FastAPI(
    title="Databricks Self-Healing Agent",
    lifespan=lifespan,
)


def _authorized(
    credentials: HTTPBasicCredentials | None = Depends(basic_auth),
) -> HTTPBasicCredentials:
    username = os.getenv("WEBHOOK_USERNAME")
    password = os.getenv("WEBHOOK_PASSWORD")
    if not username or not password:
        raise HTTPException(
            status_code=503,
            detail="Webhook Basic Authentication is not configured",
        )
    if (
        credentials is None
        or not hmac.compare_digest(credentials.username, username)
        or not hmac.compare_digest(credentials.password, password)
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials


def _create_or_get_analysis(
    event_key: str,
    build_id: int,
) -> tuple[str, str, bool]:
    now = datetime.now(timezone.utc).isoformat()
    analysis_id = uuid.uuid4().hex

    with _connect_database() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO analyses
                (id, event_key, build_id, status, created_at, updated_at)
            VALUES (?, ?, ?, 'queued', ?, ?)
            """,
            (analysis_id, event_key, build_id, now, now),
        )
        row = connection.execute(
            "SELECT id, status FROM analyses WHERE event_key = ?",
            (event_key,),
        ).fetchone()

    if row is None:
        raise RuntimeError("Unable to create or retrieve the analysis record")
    return row["id"], row["status"], cursor.rowcount == 1


def _update_analysis(
    analysis_id: str,
    status: str,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect_database() as connection:
        cursor = connection.execute(
            """
            UPDATE analyses
            SET status = ?, result_json = ?, error = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                status,
                json.dumps(result) if result is not None else None,
                error,
                now,
                analysis_id,
            ),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(f"Analysis record {analysis_id} was not found")


def _diagnose(error_text: str) -> dict[str, Any]:
    diagnosis = ErrorInterpreter().interpret(error_text)
    deterministic = MockLLMProvider().generate_diagnosis(error_text)

    llm_reported_no_error = str(
        diagnosis.get("error_type") or ""
    ).replace("_", "").replace(" ", "").casefold() in {
        "noerror",
        "none",
        "success",
    }
    if llm_reported_no_error:
        diagnosis["error_type"] = "UNKNOWN"
        diagnosis["confidence"] = 0.0
        if deterministic.get("error_type") != "UNKNOWN":
            diagnosis["error_type"] = deterministic["error_type"]
            diagnosis["root_cause"] = deterministic["root_cause"]
            diagnosis["recommended_action"] = deterministic[
                "recommended_action"
            ]
            diagnosis["confidence"] = deterministic["confidence"]
        for field in ("user", "resource", "missing_permission"):
            if deterministic.get(field):
                diagnosis[field] = deterministic[field]

    if not diagnosis.get("error_type") or diagnosis["error_type"] == "UNKNOWN":
        diagnosis["error_type"] = deterministic.get("error_type", "UNKNOWN")
    for field in ("user", "resource", "missing_permission"):
        if not diagnosis.get(field):
            diagnosis[field] = deterministic.get(field)
    for field in ("root_cause", "recommended_action"):
        if not diagnosis.get(field):
            diagnosis[field] = deterministic.get(field)
    return diagnosis


async def _analyze_build_failure(build_id: int) -> dict[str, Any]:
    context = await call_mcp_tool(
        "azure_devops_get_failed_build_context",
        {"build_id": build_id},
    )
    build = context.get("build") or {}
    failed_logs = context.get("failed_logs") or []
    timeline = context.get("timeline") or {}
    is_automatic_retry = build.get("self_heal_retry") is True

    pipeline_analysis = analyze_pipeline_timeline(timeline, failed_logs)
    error_parts = [
        failure.get("error_message", "")
        for failure in pipeline_analysis.get("failures", [])
    ]
    error_parts.extend(
        log.get("log_content") or ""
        for log in failed_logs
    )
    error_text = "\n".join(part for part in error_parts if part)
    if not error_text:
        error_text = "No failed task logs or timeline error details were found."

    diagnosis = await asyncio.to_thread(_diagnose, error_text)
    llm_reported_no_error = str(
        diagnosis.get("error_type") or ""
    ).replace("_", "").replace(" ", "").casefold() in {
        "noerror",
        "none",
        "success",
    }

    if llm_reported_no_error:
        diagnosis["error_type"] = "UNKNOWN"
        diagnosis["root_cause"] = pipeline_analysis.get("root_cause")
        diagnosis["recommended_action"] = pipeline_analysis.get(
            "recommended_action"
        )
        diagnosis["confidence"] = 0.0

    if (
        diagnosis.get("error_type") == "UNKNOWN"
        and pipeline_analysis.get("status") == "FAILED"
    ):
        diagnosis["error_type"] = pipeline_analysis["error_type"]
    if not diagnosis.get("root_cause"):
        diagnosis["root_cause"] = pipeline_analysis.get("root_cause")
    if not diagnosis.get("recommended_action"):
        diagnosis["recommended_action"] = pipeline_analysis.get(
            "recommended_action"
        )

    permission_check = None
    remediation = {"status": "NOT_APPLICABLE"}
    retry = {"status": "NOT_QUEUED"}
    if (
        diagnosis.get("error_type") == "PERMISSION_ISSUE"
        and all(
            diagnosis.get(field)
            for field in ("user", "resource", "missing_permission")
        )
    ):
        permission_check = await call_mcp_tool(
            "databricks_check_permission",
            {
                "principal": diagnosis["user"],
                "resource": diagnosis["resource"],
                "permission": diagnosis["missing_permission"],
            },
        )
        if is_automatic_retry:
            remediation = {
                "status": "SKIPPED",
                "reason": "Automatic retry builds are not remediated again.",
            }
            retry = {
                "status": "SKIPPED",
                "reason": "Automatic retry limit reached.",
            }
        elif permission_check.get("granted") is True:
            remediation = {"status": "ALREADY_GRANTED"}
            diagnosis["root_cause"] = (
                "The pipeline logs report a missing permission, but the "
                "Databricks check found that permission currently granted. "
                "The failure may have occurred before the grant, or the "
                "pipeline may be using a different identity or resource."
            )
            diagnosis["recommended_action"] = (
                "The permission is already present; do not grant it again. "
                "One retry will be queued. If it fails again, verify the "
                "execution identity and resource."
            )
        elif permission_check.get("missing_prerequisites"):
            remediation = {
                "status": "BLOCKED",
                "reason": "Required catalog/schema prerequisites are missing.",
                "missing_prerequisites": permission_check[
                    "missing_prerequisites"
                ],
            }
            diagnosis["recommended_action"] = (
                "Resolve the missing catalog/schema prerequisite permissions "
                "through the approved access process before retrying."
            )
        else:
            grant_result = await call_mcp_tool(
                "databricks_grant_permission",
                {
                    "principal": diagnosis["user"],
                    "resource": diagnosis["resource"],
                    "permission": diagnosis["missing_permission"],
                },
            )
            remediation = grant_result
            if grant_result.get("status") != "SUCCESS":
                diagnosis["recommended_action"] = (
                    "Automatic remediation was not applied. Review the "
                    "remediation status and configured permission policy."
                )
            else:
                permission_check = await call_mcp_tool(
                    "databricks_check_permission",
                    {
                        "principal": diagnosis["user"],
                        "resource": diagnosis["resource"],
                        "permission": diagnosis["missing_permission"],
                    },
                )
                if permission_check.get("granted") is not True:
                    diagnosis["recommended_action"] = (
                        "The permission grant was attempted but could not be "
                        "verified. Do not retry the pipeline until the "
                        "Databricks grant is confirmed."
                    )

        if (
            not is_automatic_retry
            and remediation.get("status") in {"SUCCESS", "ALREADY_GRANTED"}
            and permission_check.get("granted") is True
        ):
            retry = await call_mcp_tool(
                "azure_devops_queue_retry",
                {"build_id": build_id},
            )
            if retry.get("status") == "QUEUED":
                diagnosis["recommended_action"] = (
                    "The permission is already present; do not grant it "
                    "again. One pipeline retry has been queued."
                )
            else:
                diagnosis["recommended_action"] = (
                    "The permission is verified, but the pipeline retry "
                    "could not be queued."
                )

    pipeline_summary = {
        "status": pipeline_analysis.get("status"),
        "error_type": pipeline_analysis.get("error_type"),
        "failure_count": len(pipeline_analysis.get("failures", [])),
    }

    return {
        "build": build,
        "pipeline_analysis": pipeline_summary,
        "diagnosis": diagnosis,
        "databricks_permission_check": permission_check,
        "remediation": remediation,
        "pipeline_retry": retry,
    }


def _process_analysis(analysis_id: str, build_id: int) -> None:
    _update_analysis(analysis_id, "running")
    try:
        result = asyncio.run(_analyze_build_failure(build_id))
        _update_analysis(analysis_id, "completed", result=result)
        logger.info(
            "Analysis completed: id=%s build_id=%s error_type=%s",
            analysis_id,
            build_id,
            result.get("diagnosis", {}).get("error_type"),
        )
    except Exception:
        _update_analysis(
            analysis_id,
            "failed",
            error="Analysis failed; check the agent service logs.",
        )
        logger.exception(
            "Analysis failed: id=%s build_id=%s",
            analysis_id,
            build_id,
        )


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/hooks/azure-devops", status_code=202)
async def azure_devops_hook(
    request: Request,
    background_tasks: BackgroundTasks,
    _credentials: HTTPBasicCredentials = Depends(_authorized),
) -> dict[str, Any]:
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from error

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")

    event_type = str(payload.get("eventType") or "").lower()
    resource = payload.get("resource")
    if event_type != "build.complete" or not isinstance(resource, dict):
        return {"accepted": False, "reason": "unsupported_event"}

    if str(resource.get("result") or "").lower() != "failed":
        return {"accepted": False, "reason": "build_not_failed"}

    try:
        build_id = int(resource.get("id"))
    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=400,
            detail="Failed build event is missing a valid resource.id",
        ) from error
    if build_id <= 0:
        raise HTTPException(status_code=400, detail="Invalid build ID")

    delivery_id = request.headers.get("X-VSS-DeliveryId")
    subscription_id = request.headers.get("X-VSS-SubscriptionId", "default")
    event_key = (
        f"{subscription_id}:{delivery_id}"
        if delivery_id
        else f"{subscription_id}:build:{build_id}"
    )
    analysis_id, status, is_new = _create_or_get_analysis(event_key, build_id)

    if is_new:
        background_tasks.add_task(_process_analysis, analysis_id, build_id)

    return {
        "accepted": True,
        "duplicate": not is_new,
        "analysis_id": analysis_id,
        "status": status,
    }


@app.get("/analyses/{analysis_id}")
def get_analysis(
    analysis_id: str,
    _credentials: HTTPBasicCredentials = Depends(_authorized),
) -> dict[str, Any]:
    with _connect_database() as connection:
        row = connection.execute(
            """
            SELECT id, build_id, status, result_json, error, created_at,
                   updated_at
            FROM analyses WHERE id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Analysis not found")

    return {
        "analysis_id": row["id"],
        "build_id": row["build_id"],
        "status": row["status"],
        "result": (
            json.loads(row["result_json"])
            if row["result_json"] is not None
            else None
        ),
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
