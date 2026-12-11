
from agent.databricks_client import DatabricksClient


def test_permission_check():

    client = DatabricksClient()

    result = client.check_permission(
        "developer1@company.com",
        "production.claims",
        "CREATE TABLE"
    )

    print("CREATE TABLE permission:", result)


if __name__ == "__main__":
    test_permission_check()
