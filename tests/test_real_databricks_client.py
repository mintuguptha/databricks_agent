
import os
from dotenv import load_dotenv

from agent.databricks_client import DatabricksClient


load_dotenv()

client = DatabricksClient()

user = os.getenv("TEST_DATABRICKS_USER")
resource = "selfhealing_dev.devops"

if not user:
    raise ValueError("TEST_DATABRICKS_USER is missing from .env")


print("\n========== REAL UNITY CATALOG PERMISSIONS ==========")

permissions = client.get_user_permissions(user, resource)

print("User:", user)
print("Resource:", resource)
print("Catalog permissions:", permissions["catalog"])
print("Schema permissions:", permissions["schema"])

has_create_table = client.check_permission(
    user,
    resource,
    "CREATE TABLE"
)

print("Has CREATE TABLE:", has_create_table)

print("====================================================")
