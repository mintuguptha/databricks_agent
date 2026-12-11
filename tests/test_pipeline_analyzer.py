
from agent.azure_devops_client import AzureDevOpsClient
from agent.pipeline_analyzer import analyze_pipeline_timeline


def main():
    client = AzureDevOpsClient()

    timeline = client.get_build_timeline(28)

    result = analyze_pipeline_timeline(timeline)

    print("\n========== PIPELINE FAILURE ANALYSIS ==========")
    print("Status:", result["status"])
    print("Error Type:", result.get("error_type"))

    for failure in result.get("failures", []):
        print("Failed Job:", failure["job"])
        print("Error:", failure["error_message"])


if __name__ == "__main__":
    main()
