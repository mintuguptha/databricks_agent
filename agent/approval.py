
from datetime import datetime, timezone


def request_approval(user, resource, permission):

    print("\n========== HUMAN APPROVAL REQUEST ==========")

    print(f"Developer: {user}")
    print(f"Resource: {resource}")
    print(f"Requested permission: {permission}")

    print("\nApprove this permission change?")
    print("1. Approve")
    print("2. Reject")

    choice = input("\nEnter your choice (1/2): ").strip()

    if choice == "1":
        decision = "APPROVED"
    else:
        decision = "REJECTED"

    approval_record = {
        "approver": "local_operator",
        "decision": decision,
        "user": user,
        "resource": resource,
        "permission": permission,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

    return approval_record
