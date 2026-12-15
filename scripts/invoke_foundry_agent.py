
import os
import sys

from azure.identity import AzureCliCredential
from azure.ai.projects import AIProjectClient


def main():

    endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    agent_name = os.environ["FOUNDRY_AGENT_NAME"]
    build_id = os.environ["BUILD_ID"]

    if not endpoint or not agent_name or not build_id:
        raise ValueError("Missing Foundry configuration")

    print(f"Foundry endpoint: {endpoint}")
    print(f"Agent: {agent_name}")
    print(f"Failed Build ID: {build_id}")

    # Use the authenticated Azure DevOps service connection
    credential = AzureCliCredential()

    # Connect to Foundry project
    project = AIProjectClient(
        endpoint=endpoint,
        credential=credential,
        allow_preview=True
    )

    # Connect to deployed custom agent
    openai_client = project.get_openai_client(
        agent_name=agent_name
    )

    prompt = f"""
    An Azure DevOps pipeline deployment has failed.

    Failed Build ID: {build_id}

    Your task:

    1. Retrieve the failed pipeline execution details.
    2. Analyze the deployment logs.
    3. Identify the root cause.
    4. Identify the affected Databricks resource and execution identity.
    5. Recommend an approved remediation.
    6. Apply remediation only through authorized tools.
    7. Verify the remediation result.
    8. If remediation succeeds, queue a retry of the
       Azure DevOps pipeline with selfHealRetry=true.

    Do not perform unauthorized permission changes.
    Report the final result.
    """

    print("\n========== SENDING REQUEST TO FOUNDRY ==========\n")

    response = openai_client.responses.create(
        input=prompt
    )

    print("\n========== FOUNDRY AGENT RESPONSE ==========\n")
    print(response.output_text)

    project.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FOUNDRY INVOCATION FAILED: {exc}")
        sys.exit(1)
