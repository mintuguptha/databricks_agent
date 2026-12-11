
import argparse
from pathlib import Path

from dotenv import load_dotenv

from .log_analyzer import analyze_log_file
from .error_interpreter import ErrorInterpreter, MockLLMProvider
from .databricks_client import DatabricksClient
from .permission_checker import check_permission
from .remediation import evaluate_remediation
from .approval import request_approval
from .remediation_executor import RemediationExecutor
from .audit_logger import log_event
from .azure_devops_client import AzureDevOpsClient
from .pipeline_analyzer import analyze_pipeline_timeline
from .identity_resolver import resolve_execution_identity

load_dotenv()


def main(argv=None):

    parser = argparse.ArgumentParser(
        description="Analyze and remediate DevOps deployment failures."
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument(
        "--build-id",
        type=int,
        help="Azure DevOps build ID to analyze."
    )
    source_group.add_argument(
        "--sample-log",
        action="store_true",
        help="Analyze the local sample permission error log."
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Queue a retry without waiting for it to complete."
    )
    args = parser.parse_args(argv)

    print("\n========== SELF-HEALING DEVOPS AGENT ==========")

    if args.build_id is not None:
        source = "1"
        build_id = args.build_id
    elif args.sample_log:
        source = "2"
        build_id = None
    else:
        print("1. Analyze Azure DevOps build")
        print("2. Analyze local sample log")
        source = input("\nSelect input source (1/2): ").strip()
        build_id = None

        if source == "1":
            build_id_input = input(
                "Enter Azure DevOps Build ID: "
            ).strip()

            if not build_id_input.isdigit():
                print("Invalid build ID.")
                return 2

            build_id = int(build_id_input)
        elif source != "2":
            print("Invalid selection.")
            return 2

    client = DatabricksClient()
    interpreter = ErrorInterpreter()

    # 1. Get failure information
    if source == "1":
        print("\n========== FETCHING AZURE DEVOPS BUILD ==========")

        try:
            azdo_client = AzureDevOpsClient()
            timeline = azdo_client.get_build_timeline(build_id)
            failed_logs = azdo_client.get_failed_task_logs(
                build_id,
                timeline
            )

        except Exception as error:
            print("Unable to retrieve build timeline or task logs:", error)
            return 1

        pipeline_result = analyze_pipeline_timeline(
            timeline,
            failed_logs
        )

        print("\n========== FAILED TASK LOGS ==========")

        for task in failed_logs:
            print("\nTask:", task["task_name"])
            print("Type:", task["record_type"])
            print("Log ID:", task["log_id"])

            if (
                task["log_content"]
                and task["log_content"].startswith("Unable to fetch log:")
            ):
                print(task["log_content"])
            elif task["log_content"]:
                print("Log retrieved successfully.")
            else:
                print("No task log available.")

        if pipeline_result["status"] != "FAILED":
            print("No failure details found in this build timeline.")
            return 1

        print("\n========== PIPELINE FAILURE ANALYSIS ==========")

        for key, value in pipeline_result.items():
            if key != "failures":
                print(f"{key}: {value}")

        for failure in pipeline_result["failures"]:
            print("Failed job:", failure["job"])
            print("Error:", failure["error_message"])

        error_parts = [
            failure["error_message"]
            for failure in pipeline_result["failures"]
        ]

        for task in failed_logs:
            if task["log_content"]:
                error_parts.append(task["log_content"][-30000:])

        error_text = "\n".join(error_parts)

        # 2. Interpret actual pipeline failure
        diagnosis = interpreter.interpret(error_text)
        deterministic_diagnosis = MockLLMProvider().generate_diagnosis(
            error_text
        )

        pipeline_error_type = pipeline_result.get("error_type")

        if (
            not diagnosis.get("error_type")
            or diagnosis["error_type"] == "UNKNOWN"
        ):
            fallback_error_type = deterministic_diagnosis.get("error_type")
            if fallback_error_type and fallback_error_type != "UNKNOWN":
                diagnosis["error_type"] = fallback_error_type
            else:
                diagnosis["error_type"] = pipeline_error_type or "UNKNOWN"

        for field in ["user", "resource", "missing_permission"]:
            if not diagnosis.get(field):
                diagnosis[field] = deterministic_diagnosis.get(field)

        if not diagnosis.get("root_cause"):
            diagnosis["root_cause"] = (
                pipeline_result.get("root_cause")
                or deterministic_diagnosis.get("root_cause")
            )

        if not diagnosis.get("recommended_action"):
            diagnosis["recommended_action"] = pipeline_result.get(
                "recommended_action"
            ) or deterministic_diagnosis.get("recommended_action")

        log_event("AZURE_DEVOPS_BUILD_ANALYZED", {
            "build_id": build_id,
            "pipeline_result": pipeline_result,
            "diagnosis": diagnosis
        })

    elif source == "2":

        log_file = "data/sample_logs/permission_error.log"

        print("\nUsing local sample log:", log_file)

        log_content = Path(log_file).read_text(encoding="utf-8")

        analysis = analyze_log_file(log_file)

        diagnosis = interpreter.interpret(log_content)

        # Deterministic extraction as fallback
        for field in ["user", "resource", "missing_permission"]:
            if not diagnosis.get(field):
                diagnosis[field] = analysis.get(field)

        if diagnosis["error_type"] == "UNKNOWN":
            diagnosis["error_type"] = analysis["error_type"]

    else:
        print("Invalid selection.")
        return 2

    # Resolve the actual execution identity
    identity_result = resolve_execution_identity(diagnosis)

    diagnosis["identity_resolution"] = identity_result

    print("\n========== EXECUTION IDENTITY VALIDATION ==========")

    for key, value in identity_result.items():
        print(f"{key}: {value}")

    # Never remediate a permission issue without an identified identity
    if (
        diagnosis["error_type"] == "PERMISSION_ISSUE"
        and identity_result["status"] != "IDENTIFIED_FROM_ERROR_LOG"
    ):
        print("\nExecution identity unresolved.")
        print("Permission remediation stopped for safety.")
        return 1

    # 3. Display diagnosis
    print("\n========== AI ERROR INTERPRETATION ==========")

    

    for key, value in diagnosis.items():
        print(f"{key}: {value}")

    log_event("AI_ERROR_INTERPRETED", diagnosis)

    # 3. Handle non-permission errors
    if diagnosis["error_type"] != "PERMISSION_ISSUE":
        print("\nAutomatic permission remediation is not applicable.")
        print("Recommended action:", diagnosis["recommended_action"])
        return 1

    user = diagnosis["user"]
    resource = diagnosis["resource"]
    required_permission = diagnosis["missing_permission"]

    if not all([user, resource, required_permission]):
        print("\nInsufficient information for remediation.")
        return 1

    # 4. Check existing permissions
    print("\n========== PERMISSION VALIDATION ==========")

    permission_result = check_permission(
        user,
        resource,
        required_permission,
        client
    )

    print(f"Permission granted: {permission_result['granted']}")
    print(f"Reason: {permission_result['reason']}")

    log_event("PERMISSION_VALIDATED", {
        "user": user,
        "resource": resource,
        "permission": required_permission,
        "result": permission_result
    })

    if permission_result.get("missing_prerequisites"):
        print("\nRequired prerequisite permissions are missing.")
        print("Missing:", permission_result["missing_prerequisites"])
        print("Automatic remediation stopped for safety.")

        log_event(
            "PREREQUISITE_PERMISSION_MISSING",
            permission_result
        )
        return 1

    if permission_result["granted"]:
        print("\nPermission already exists. No remediation required.")

        log_event(
            "REMEDIATION_SKIPPED_ALREADY_GRANTED",
            {
                "user": user,
                "resource": resource,
                "permission": required_permission,
                "reason": "Permission already exists"
            }
        )

        # Retry the failed Azure DevOps build without granting again
        if source == "1":
            print("\nPermission is already available.")
            print("Proceeding directly to pipeline retry.")

            try:
                retry_build = azdo_client.queue_retry_build(build_id)
                retry_build_id = retry_build.get("id")

                if not retry_build_id:
                    raise ValueError("Retry build ID was not returned.")

                log_event("PIPELINE_RETRY_QUEUED", {
                    "original_build_id": build_id,
                    "retry_build_id": retry_build_id
                })

                if args.no_wait:
                    retry_build_url = (
                        (retry_build.get("_links") or {})
                        .get("web", {})
                        .get("href")
                        or (
                            "https://dev.azure.com/"
                            f"{azdo_client.organization}/"
                            f"{azdo_client.project}/_build/results"
                            f"?buildId={retry_build_id}"
                        )
                    )
                    print("Retry build queued:", retry_build_id)
                    print("Retry build URL:", retry_build_url)
                    print("Not waiting for completion (--no-wait).")
                else:
                    retry_result = azdo_client.wait_for_build(
                        retry_build_id,
                        timeout_seconds=900,
                        poll_interval=15
                    )

                    print("\n========== RETRY RESULT ==========")

                    for key, value in retry_result.items():
                        print(f"{key}: {value}")

                    log_event("PIPELINE_RETRY_RESULT", retry_result)

                    if (
                        retry_result.get("status") != "COMPLETED"
                        or retry_result.get("result") != "SUCCEEDED"
                    ):
                        print("\nRETRY DID NOT SUCCEED.")
                        return 1

            except Exception as error:
                print("\nPipeline retry failed:", error)

                log_event("PIPELINE_RETRY_FAILED", {
                    "original_build_id": build_id,
                    "error": str(error)
                })
                return 1

        return 0

    # 5. Evaluate security policy
    print("\n========== REMEDIATION POLICY EVALUATION ==========")

    decision = evaluate_remediation(
        resource,
        required_permission
    )

    for key, value in decision.items():
        print(f"{key}: {value}")

    log_event("REMEDIATION_EVALUATED", decision)

    if decision["decision"] == "REJECTED":
        print("\nRemediation rejected by policy.")
        return 1

    if decision["decision"] == "APPROVAL_REQUIRED":
        approval = request_approval(
            user,
            resource,
            required_permission
        )

        log_event("APPROVAL_RECORDED", approval)

        print("\n========== APPROVAL RESULT ==========")
        for key, value in approval.items():
            print(f"{key}: {value}")

        if approval["decision"] != "APPROVED":
            print("\nRemediation cancelled.")
            return 1

    elif decision["decision"] == "APPROVED":
        print("\nPolicy approved automatic remediation.")

        approval = {
            "approver": "policy_engine",
            "decision": "APPROVED",
            "user": user,
            "resource": resource,
            "permission": required_permission,
            "approval_type": "AUTOMATIC_POLICY_APPROVAL"
        }

        log_event("AUTOMATIC_POLICY_APPROVAL", approval)

    else:
        print("\nUnknown policy decision. Remediation stopped.")
        return 1

    # Require verified identity before remediation
    if not identity_result.get("registry_verified"):
        print("\nIdentity is not verified. Remediation blocked.")
        return 1

    executor = RemediationExecutor(client)
    execution_result = executor.execute(approval)


    log_event("REMEDIATION_EXECUTED", execution_result)

    print("\n========== REMEDIATION EXECUTION ==========")
    print("status:", execution_result["status"])
    print("message:", execution_result["message"])

    if execution_result["status"] != "SUCCESS":
        print("\nRemediation execution failed.")
        return 1

    verification = client.verify_permission(
        user,
        resource,
        required_permission
    )

    print("\n========== POST-REMEDIATION VERIFICATION ==========")
    print("Permission verified:", verification)

    log_event(
        "REMEDIATION_VERIFIED",
        {
            "user": user,
            "resource": resource,
            "permission": required_permission,
            "verified": verification
        }
    )

    if verification:
        print("\nSUCCESS: Real Databricks permission remediation completed.")
        print("Unity Catalog grant verified successfully.")

        # Retry only when the original input was an Azure DevOps build
        if source == "1":

            print("\n========== AZURE DEVOPS PIPELINE RETRY ==========")

            try:
                retry_build = azdo_client.queue_retry_build(build_id)

                retry_build_id = retry_build.get("id")

                if not retry_build_id:
                    raise ValueError(
                        "Azure DevOps did not return a retry build ID."
                    )

                log_event("PIPELINE_RETRY_QUEUED", {
                    "original_build_id": build_id,
                    "retry_build_id": retry_build_id
                })

                print("Original build ID:", build_id)
                print("Retry build ID:", retry_build_id)

                if args.no_wait:
                    retry_build_url = (
                        (retry_build.get("_links") or {})
                        .get("web", {})
                        .get("href")
                        or (
                            "https://dev.azure.com/"
                            f"{azdo_client.organization}/"
                            f"{azdo_client.project}/_build/results"
                            f"?buildId={retry_build_id}"
                        )
                    )
                    print("Retry build URL:", retry_build_url)
                    print("Not waiting for completion (--no-wait).")
                    return 0
                else:
                    print("\nMonitoring retry build...")

                    retry_result = azdo_client.wait_for_build(
                        retry_build_id,
                        timeout_seconds=900,
                        poll_interval=15
                    )

                    print("\n========== RETRY RESULT ==========")

                    for key, value in retry_result.items():
                        print(f"{key}: {value}")

                    log_event("PIPELINE_RETRY_RESULT", retry_result)

                    if (
                        retry_result["status"] == "COMPLETED"
                        and retry_result["result"] == "SUCCEEDED"
                    ):
                        print("\nSUCCESS: Self-healing workflow completed.")
                        print("The retried Azure DevOps pipeline succeeded.")

                    else:
                        print("\nRETRY DID NOT SUCCEED.")
                        print("Check the retry build logs in Azure DevOps.")
                        return 1

            except Exception as error:
                print("\nPipeline retry failed:", error)

                log_event("PIPELINE_RETRY_FAILED", {
                    "original_build_id": build_id,
                    "error": str(error)
                })
                return 1

    else:
        print("\nFAILED: Databricks permission verification failed.")
        print("Pipeline retry skipped for safety.")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
