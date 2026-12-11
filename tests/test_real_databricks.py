
import os
from dotenv import load_dotenv
from databricks import sql

load_dotenv()

with sql.connect(
    server_hostname=os.getenv("DATABRICKS_HOST").replace("https://", "").rstrip("/"),
    http_path=os.getenv("DATABRICKS_HTTP_PATH"),
    access_token=os.getenv("DATABRICKS_TOKEN")
) as connection:

    with connection.cursor() as cursor:

        queries = [
            ("CATALOG DETAILS",
             "DESCRIBE CATALOG EXTENDED selfhealing_dev"),

            ("SCHEMA DETAILS",
             "DESCRIBE SCHEMA EXTENDED selfhealing_dev.devops"),

            ("TABLE DETAILS",
             "DESCRIBE TABLE EXTENDED selfhealing_dev.devops.deployment_test")
        ]

        for title, query in queries:
            print(f"\n========== {title} ==========")
            cursor.execute(query)

            for row in cursor.fetchall():
                print(row)
