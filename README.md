# Databricks Self-Healing Agent

The agent can receive Azure DevOps build-completion service hooks over HTTP.
The FastAPI service validates failed-build events, queues an analysis, and
returns an analysis ID. Its worker uses an MCP client to call the separate
MCP server, which exposes Azure DevOps and Databricks tools.

```text
Azure DevOps service hook
  -> FastAPI webhook (/hooks/azure-devops)
  -> agent worker (existing Groq/deterministic diagnosis)
  -> MCP server
       - azure_devops_get_failed_build_context
       - databricks_check_permission
       - databricks_grant_permission (policy-gated)
       - azure_devops_queue_retry (one retry only)
```

For permission failures, the worker checks the current grants. If access is
missing, the MCP server verifies the principal against `data/identities.json`
and applies only permissions allowed by `data/approved_permissions.json`
with `approval_required` set to `false`. It verifies the grant before queuing
one retry. Missing catalog/schema prerequisites, unregistered principals,
disallowed permissions, or policies requiring human approval stop automation.
An automatic retry is marked with the `selfHealRetry` pipeline parameter and
cannot trigger another grant or retry. The existing CLI (`python -m
agent.main`) remains available for manual use.

## Configuration

Set these variables in the environment or a local `.env` file. Do not commit
credentials.

| Variable | Used by | Purpose |
| --- | --- | --- |
| `AZDO_ORG` | MCP server | Azure DevOps organization |
| `AZDO_PROJECT` | MCP server | Azure DevOps project |
| `AZDO_PAT` | MCP server | PAT with build/log read and queue-build access |
| `DATABRICKS_HOST` | MCP server | Databricks workspace URL |
| `DATABRICKS_TOKEN` | MCP server | Token allowed to inspect and grant configured Unity Catalog permissions |
| `DATABRICKS_HTTP_PATH` | MCP server | SQL warehouse HTTP path |
| `MCP_ACCESS_TOKEN` | Both services | Shared bearer token protecting MCP HTTP |
| `MCP_SERVER_URL` | Agent service | MCP endpoint; defaults to `http://127.0.0.1:8001/mcp` |
| `WEBHOOK_USERNAME` | Agent service | Basic-auth username for the service hook and results API |
| `WEBHOOK_PASSWORD` | Agent service | Basic-auth password for the service hook and results API |
| `AGENT_DATABASE_PATH` | Agent service | SQLite analysis status/result file; defaults to `data/agent_analyses.sqlite3` |
| `LLM_PROVIDER` | Agent service | Existing diagnosis provider; set to `groq` to use Groq |
| `GROQ_API_KEY` | Agent service | Required when `LLM_PROVIDER=groq` |
| `GROQ_MODEL` | Agent service | Optional Groq model override |

Use separate, least-privilege credentials for Azure DevOps and Databricks.
Keep the MCP endpoint on a private network and use a strong random
`MCP_ACCESS_TOKEN`.

## Run locally

Install dependencies from the repository root:

```powershell
python -m pip install -r requirements.txt
```

Start the MCP server:

```powershell
python -m uvicorn agent.mcp_server:app --host 127.0.0.1 --port 8001
```

In another terminal, start the FastAPI agent:

```powershell
python -m uvicorn agent.webhook:app --host 127.0.0.1 --port 8000
```

The service-hook URL is `https://<reachable-agent-host>/hooks/azure-devops`.
Configure an Azure DevOps **Build completed** service hook, filtered to failed
builds, and set its HTTP Basic Authentication credentials to
`WEBHOOK_USERNAME` and `WEBHOOK_PASSWORD`. The agent must be reachable from
Azure DevOps; for local development, expose it only through a secured tunnel.

The hook responds quickly with an analysis ID. Query its status/result at
`GET /analyses/{analysis_id}` using the same Basic Authentication credentials.
`GET /healthz` is an unauthenticated liveness check.

The included worker runs in the FastAPI process. For production deployments
with multiple replicas or guaranteed recovery after process restarts, replace
the in-process background task with a durable queue such as Azure Service Bus.
