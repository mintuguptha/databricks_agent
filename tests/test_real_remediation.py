
import os
from dotenv import load_dotenv

from agent.databricks_client import DatabricksClient

load_dotenv()

client = DatabricksClient()

user = os.getenv("TEST_DATABRICKS_USER")
resource = "selfhealing_dev.devops"
permission = "CREATE TABLE"

print("\n========== REAL PERMISSION REMEDIATION ==========")

before = client.check_permission(user, resource, permission)
print("Before remediation:", before)

if not before:
    result = client.grant_permission(
        user,
        resource,
        permission
    )
    print("Grant executed:", result)

after = client.verify_permission(
    user,
    resource,
    permission
)

print("After remediation:", after)

if after:
    print("SUCCESS: CREATE TABLE permission verified.")
else:
    print("FAILED: Permission could not be verified.")

print("=================================================")
