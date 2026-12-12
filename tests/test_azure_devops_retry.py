import pytest

from agent.azure_devops_client import AzureDevOpsClient


def test_automatic_retry_build_cannot_be_retried_again():
    client = AzureDevOpsClient.__new__(AzureDevOpsClient)
    client.get_build = lambda _build_id: {
        "status": "completed",
        "result": "failed",
        "definition": {"id": 10},
        "sourceBranch": "refs/heads/main",
        "templateParameters": {"selfHealRetry": True},
    }

    with pytest.raises(ValueError, match="retry limit"):
        client.queue_retry_build(23)


def test_automatic_retry_is_detected_in_build_parameters_json():
    assert AzureDevOpsClient.is_automatic_retry({
        "parameters": '{"selfHealRetry": true}',
    })
