
from agent.azure_devops_client import AzureDevOpsClient


def main():

    client = AzureDevOpsClient()

    build_id = 28

    timeline = client.get_build_timeline(build_id)

    print("\n========== BUILD TIMELINE ==========")

    for record in timeline.get("records", []):
        print("----------------------------------")
        print("Name:", record.get("name"))
        print("Type:", record.get("type"))
        print("State:", record.get("state"))
        print("Result:", record.get("result"))
        print("Error Count:", record.get("errorCount"))
        print("Issues:", record.get("issues"))

    print("\n========== FAILED BUILD LOGS ==========")

    logs = client.get_build_logs(build_id)

    print("\n========== BUILD LOG SUMMARY ==========")

    for log in logs:
        print({
            "id": log.get("id"),
            "type": log.get("type"),
            "lineCount": log.get("lineCount"),
            "url": log.get("url")
        })

    for log in logs:
        log_id = log.get("id")

        print(f"\n--- Log ID: {log_id} ---")

        content = client.get_log_content(build_id, log_id)

        print(content[-3000:])

    print("\n========== AZURE DEVOPS BUILDS ==========")

    builds = client.get_recent_builds(top=10)

    if not builds:
        print("No builds found.")
        return

    for build in builds:
        print("----------------------------------")
        print("Build ID:", build.get("id"))
        print("Build Number:", build.get("buildNumber"))
        print("Status:", build.get("status"))
        print("Result:", build.get("result"))
        print("Definition:", build.get("definition", {}).get("name"))
        print("URL:", build.get("url"))


if __name__ == "__main__":
    main()
