
import os
from databricks import sql

host = os.environ["TEST_DATABRICKS_HOST"].replace("https://", "").rstrip("/")
token = os.environ["TEST_DATABRICKS_TOKEN"]
http_path = os.environ["TEST_DATABRICKS_HTTP_PATH"]

connection = sql.connect(
    server_hostname=host,
    http_path=http_path,
    access_token=token
)

try:
    with connection.cursor() as cursor:

        cursor.execute("SELECT current_user()")
        identity = cursor.fetchone()[0]
        print(f"Databricks execution identity: {identity}")

        print("Attempting table creation...")

        cursor.execute("""
            CREATE TABLE selfhealing_dev.devops.pipeline_permission_test_2 (
                id INT,
                app STRING,
                status STRING
            )
        """)

        print("SUCCESS: Table created.")

finally:
    connection.close()
