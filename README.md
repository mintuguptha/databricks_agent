# Databricks Self-Healing Agent

This project analyzes failed Azure DevOps builds, checks the relevant
Databricks Unity Catalog permissions, and can apply a policy-approved grant
before queuing one guarded pipeline retry.

The pipeline itself does not run the agent. Azure DevOps sends a service-hook
event to the FastAPI agent; the agent calls a separate MCP server for its
Azure DevOps and Databricks operations.

## Architecture

```text
Azure DevOps failed build
        |
        | Build completed service hook (HTTPS + Basic Auth)
        v
FastAPI agent :8000
  - validates and deduplicates the event
  - stores analysis status in SQLite
  - fetches build context through its MCP client
  - asks Groq / Azure OpenAI, or deterministic fallback, to diagnose logs
  - applies policy and identity checks before any grant
        |
        | MCP Streamable HTTP + Bearer token
        v
MCP server :8001
  - Azure DevOps REST client (read logs / queue retry)
  - Databricks SQL client (check / grant Unity Catalog privileges)
        |
        v
Databricks permission verification -> one Azure DevOps retry
```

The MCP server exposes four tools. They are Python functions decorated with
`@mcp.tool()` in `agent/mcp_server.py`; their names and input schemas are
published to MCP clients when the server starts.

| MCP tool | Purpose |
| --- | --- |
| `azure_devops_get_failed_build_context` | Fetches build details, timeline, and bounded failed-task logs. Task logs are prioritized, and excerpts preserve both the beginning and end of long logs. |
| `databricks_check_permission` | Checks the requested Unity Catalog privilege and required catalog/schema prerequisite privileges. |
| `databricks_grant_permission` | Grants a permission only when the principal is registered and the local catalog policy explicitly auto-approves it. |
| `azure_devops_queue_retry` | Queues a retry of the failed build and marks it as an automatic retry. |

`agent/mcp_client.py` connects to the MCP server and calls tools. The tool
sequence is selected by the FastAPI workflow in `agent/webhook.py`; Groq or
Azure OpenAI diagnoses logs but does not select or execute tools.

## Failure and remediation flow

1. Azure DevOps sends a `build.complete` event whose result is `failed`.
2. FastAPI authenticates the request, checks the event, and records an
   analysis ID. Duplicate deliveries are deduplicated.
3. The worker calls `azure_devops_get_failed_build_context` and analyzes the
   failed timeline records and logs.
4. `ErrorInterpreter` uses the selected LLM provider. A deterministic
   interpreter supplements missing fields and handles inconclusive model
   responses.
5. For a permission diagnosis with a principal, resource, and privilege, the
   worker calls `databricks_check_permission`.
6. If all required permissions already exist, no grant is made. The worker
   can queue one retry of the failed build.
7. If the requested privilege is missing, the MCP grant tool checks the
   identity registry, catalog policy, and grant allowlist. It applies the
   grant only when policy returns `APPROVED`.
8. The worker checks permissions again. It queues a retry only after the
   permission check confirms access.
9. The retry has the `selfHealRetry` template parameter set to `true`. A retry
   build is analyzed but is not granted permissions or retried again.

The retry tool queues the build; it does not wait for the pipeline to finish.
Use the returned Azure DevOps build URL to check whether the retry succeeded.

### Fail-closed cases

Automation does not grant or retry when:

- The principal is missing from `data/identities.json`.
- The resource has no entry in `data/approved_permissions.json`.
- The requested privilege is not allowed by the catalog policy or the
  executor allowlist.
- The policy has `approval_required: true`.
- Required `USE CATALOG` or `USE SCHEMA` prerequisites are missing.
- The grant cannot be verified.
- The build is already an automatic retry.

Human approval-required policies do not currently have an approval web flow;
they stop automation and require a separate approved access process. The
interactive approval helper is for the legacy CLI.

Permission checks reflect the current Databricks grants. They do not reconstruct
historical grants at the time an older build ran. An old permission failure
can therefore be followed by a successful current permission check.

## Configuration

Set settings in the process environment or in a local `.env` file in the
project root. Use `NAME=value` syntax. Never commit or share credentials.

### Azure DevOps and Databricks

| Variable | Service | Description |
| --- | --- | --- |
| `AZDO_ORG` | MCP server | Azure DevOps organization name. |
| `AZDO_PROJECT` | MCP server | Azure DevOps project name or ID. |
| `AZDO_PAT` | MCP server | PAT with permissions to read builds/logs and queue a build. |
| `DATABRICKS_HOST` | MCP server | Workspace URL, for example `https://<workspace-host>`. |
| `DATABRICKS_TOKEN` | MCP server | Databricks credential able to inspect grants and grant the policy-approved privileges on the intended securables. Scope its authority narrowly. |
| `DATABRICKS_HTTP_PATH` | MCP server | SQL warehouse HTTP path used by the Databricks SQL connector. |

### Agent, MCP, and LLM

| Variable | Service | Description |
| --- | --- | --- |
| `MCP_ACCESS_TOKEN` | Both | Shared random Bearer token. Protects MCP HTTP access; must match on the agent and MCP server. |
| `MCP_SERVER_URL` | Agent | MCP endpoint. Defaults to `http://127.0.0.1:8001/mcp` for local co-hosting. |
| `MCP_HOST` | MCP server | Bind address when running `agent.mcp_server` directly; defaults to `127.0.0.1`. |
| `MCP_PORT` | MCP server | Bind port when running `agent.mcp_server` directly; defaults to `8001`. |
| `WEBHOOK_USERNAME` | Agent | Basic Auth username for the webhook and analysis-results API. |
| `WEBHOOK_PASSWORD` | Agent | Basic Auth password for the webhook and analysis-results API. |
| `AGENT_DATABASE_PATH` | Agent | SQLite analysis database path; defaults to `data/agent_analyses.sqlite3`. |
| `LLM_PROVIDER` | Agent | `groq`, `azure_openai`, or `mock`. Defaults to `mock`. |
| `GROQ_API_KEY` | Agent | Required for `LLM_PROVIDER=groq`. |
| `GROQ_MODEL` | Agent | Optional Groq model name; the code has a default. |
| `AZURE_OPENAI_ENDPOINT` | Agent | Azure OpenAI endpoint when using `azure_openai`. |
| `AZURE_OPENAI_API_KEY` | Agent | Azure OpenAI key when using `azure_openai`. |
| `AZURE_OPENAI_API_VERSION` | Agent | Azure OpenAI API version when using `azure_openai`. |
| `AZURE_OPENAI_DEPLOYMENT` | Agent | Azure OpenAI deployment name when using `azure_openai`. |

`load_dotenv()` loads local `.env` values. Existing operating-system
environment variables may take precedence. Restart the affected service after
changing configuration.

## Permission policy and identity registry

`data/identities.json` is the allowlist of principals the agent may act on.
Register a principal there before enabling automatic permission changes.

`data/approved_permissions.json` maps catalog names to allowed privileges and
an `approval_required` flag. Automatic grants are permitted only when:

- The resource's catalog has a policy.
- The requested privilege is in that policy's `allowed_permissions`.
- `approval_required` is `false`.
- The principal is in the identity registry.
- The permission is also allowed by `RemediationExecutor`.

The checked-in example currently has an auto-approved policy for
`selfhealing_dev`. Review and adjust this policy for your environment; do not
enable broad privileges merely to make remediation pass.

`USE CATALOG` and `USE SCHEMA` are checked as prerequisites. If they are
missing, this agent stops instead of automatically granting those prerequisites.

## Run locally (Windows PowerShell)

Run commands from the repository root (`databricks-self-healing`).

Install dependencies:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the MCP server in one terminal:

```powershell
.\venv\Scripts\python.exe -m uvicorn agent.mcp_server:app --host 127.0.0.1 --port 8001
```

Start the FastAPI agent in another terminal:

```powershell
.\venv\Scripts\python.exe -m uvicorn agent.webhook:app --host 127.0.0.1 --port 8000
```

`http://127.0.0.1:8000/healthz` is an unauthenticated liveness check. Opening
the MCP URL in a browser is not a valid MCP client request; the MCP endpoint
expects its protocol and a Bearer token.

## Webhook and results API

### Azure DevOps service hook

Configure a **Build completed** service hook that sends failed-build events to:

```text
https://<public-agent-host>/hooks/azure-devops
```

Use HTTP Basic Authentication matching `WEBHOOK_USERNAME` and
`WEBHOOK_PASSWORD`. Azure DevOps must be able to reach the FastAPI host over
HTTPS. A local `127.0.0.1` address is not reachable by Azure DevOps; for local
testing, submit a test request from the same machine or use a secured tunnel.

Expected event shape:

```json
{
  "eventType": "build.complete",
  "resource": {
    "id": 123,
    "result": "failed"
  }
}
```

Replace `123` with a real failed build ID the configured PAT can read. A
manually resubmitted event should use a new `X-VSS-DeliveryId`; repeating an
event ID returns the existing analysis instead of processing it again.
Submitting an old failed build can queue a real pipeline retry, so only do
that when rerunning its deployment steps is safe.

The hook quickly responds with HTTP `202` and an `analysis_id`. Unsupported or
non-failed events are acknowledged but not analyzed.

### Endpoints

| Method and path | Authentication | Purpose |
| --- | --- | --- |
| `GET /healthz` | None | Liveness check. |
| `POST /hooks/azure-devops` | HTTP Basic | Accept a failed-build service-hook event. |
| `GET /analyses/{analysis_id}` | HTTP Basic | Read the analysis status, diagnosis, grant result, and retry details. |

Analysis status progresses through `queued`, `running`, and `completed` or
`failed`. A completed analysis may report a retry as `QUEUED`; check the
returned Azure DevOps build URL for the final pipeline result.

## Azure DevOps pipeline

`azure-pipelines.yml` builds/deploys the Databricks workload. It no longer
installs or runs the agent inside the pipeline. Self-healing is triggered by
the separate service-hook deployment. The `selfHealRetry` YAML parameter
marks the single retry to prevent retry loops.

The MCP server's Azure DevOps PAT needs build/log read access and permission
to queue builds. The Databricks credential needs only the rights required for
grant inspection and the configured automatic grants.

## Tests and development

Run the focused unit tests from the project root:

```powershell
.\venv\Scripts\python.exe -m pytest tests\test_agent_webhook.py tests\test_mcp_server.py tests\test_azure_devops_retry.py tests\test_pipeline_analyzer.py -q
```

These tests mock cloud clients. Files named `test_real_*` and tests that call
Groq or real service clients may access external systems or modify resources;
inspect their setup and use only with an explicitly configured test workspace.

Useful source files:

| Path | Responsibility |
| --- | --- |
| `agent/webhook.py` | FastAPI endpoints, event deduplication, diagnosis, policy-gated workflow orchestration, SQLite results. |
| `agent/mcp_client.py` | MCP Streamable HTTP client and tool-call handling. |
| `agent/mcp_server.py` | MCP tool definitions and authenticated HTTP server. |
| `agent/azure_devops_client.py` | Azure DevOps REST API, log retrieval, retry validation, and queueing. |
| `agent/databricks_client.py` | Unity Catalog grant checks and allowlisted SQL grants. |
| `agent/permission_checker.py` | Checks required grants and catalog/schema prerequisites. |
| `agent/remediation.py` | Catalog policy evaluation. |
| `agent/remediation_executor.py` | Permission allowlist and grant execution. |
| `agent/identity_resolver.py` | Principal lookup against the identity registry. |
| `agent/error_interpreter.py`, `agent/llm_provider.py` | LLM provider selection and deterministic/LLM diagnosis. |
| `agent/pipeline_analyzer.py` | Deterministic timeline and log failure classification. |
| `data/approved_permissions.json` | Catalog privilege allowlist and approval policy. |
| `data/identities.json` | Allowed user/service-principal/group identities. |
| `data/sample_logs/` | Local diagnosis examples. |
| `data/audit/` | Runtime permission-remediation audit events. |

## Operational limitations

- The FastAPI worker uses in-process background tasks. A process restart can
  interrupt work; production deployments should use a durable queue such as
  Azure Service Bus.
- Analysis state uses local SQLite by default. Multi-instance deployments
  should use shared durable storage.
- The MCP server should stay on a private network and use a strong
  `MCP_ACCESS_TOKEN`. Expose the FastAPI webhook through HTTPS and restrict
  access with strong Basic Auth credentials or an enterprise ingress/auth
  layer.
- Store production secrets in a managed secret store, not in source control
  or logs. Rotate any credentials that have been exposed.
- The agent grants only policy-approved permissions and retries at most once;
  it does not remediate arbitrary pipeline failures.
