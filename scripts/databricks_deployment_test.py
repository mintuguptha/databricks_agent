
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
        print("Connected to Databricks.")
        print("Attempting Unity Catalog table creation...")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS
            selfhealing_dev.devops.pipeline_permission_test (
                id INT,
                app STRING,
                status STRING
            )
        """)

        print("SUCCESS: Table creation completed.")

finally:
    connection.close()
