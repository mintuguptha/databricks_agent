
import os
import re

from dotenv import load_dotenv
from databricks import sql


class DatabricksClient:
    """
    Real Unity Catalog client using the Databricks SQL Connector.

    Credentials must belong to the remediation account, which has
    authority to inspect and grant the required permissions.
    """

    ALLOWED_PERMISSIONS = {
        "USE CATALOG",
        "USE SCHEMA",
        "CREATE TABLE",
        "SELECT",
        "MODIFY",
    }

    def __init__(self):
        load_dotenv()

        self.host = os.getenv("DATABRICKS_HOST")
        self.token = os.getenv("DATABRICKS_TOKEN")
        self.http_path = os.getenv("DATABRICKS_HTTP_PATH")

        if not all([self.host, self.token, self.http_path]):
            raise ValueError(
                "Missing DATABRICKS_HOST, DATABRICKS_TOKEN, "
                "or DATABRICKS_HTTP_PATH in .env"
            )

        self.server_hostname = (
            self.host.replace("https://", "").rstrip("/")
        )

    def _connect(self):
        return sql.connect(
            server_hostname=self.server_hostname,
            http_path=self.http_path,
            access_token=self.token,
        )

    def _validate_identifier(self, value):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError(f"Invalid Databricks identifier: {value}")
        return f"`{value}`"


    def _resource_parts(self, resource, allowed_lengths=(2, 3)):
        parts = resource.split(".")

        if len(parts) not in allowed_lengths:
            raise ValueError(
                f"Expected resource with {allowed_lengths} components"
            )
        return [self._validate_identifier(p) for p in parts]


    def _quote_principal(self, user):
        if not user or "\n" in user or "\r" in user:
            raise ValueError("Invalid principal")

        return "`" + user.replace("`", "``") + "`"

    def _show_grants(self, object_type, resource):
        if object_type == "CATALOG":
            parts = self._resource_parts(resource, allowed_lengths=(1,))
            target = parts[0]

        elif object_type == "SCHEMA":
            parts = self._resource_parts(resource)
            if len(parts) < 2:
                raise ValueError("Schema resource is required")
            target = f"{parts[0]}.{parts[1]}"

        elif object_type == "TABLE":
            parts = self._resource_parts(resource)
            if len(parts) != 3:
                raise ValueError("Table resource is required")
            target = ".".join(parts)

        else:
            raise ValueError("Unsupported Unity Catalog object type")

        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SHOW GRANTS ON {object_type} {target}")

                columns = [
                    column[0].lower()
                    for column in cursor.description
                ]

                rows = []
                for row in cursor.fetchall():
                    rows.append(dict(zip(columns, row)))

                return rows

    def get_user_permissions(self, user, resource):
        parts = resource.split(".")

        if len(parts) not in (2, 3):
            raise ValueError(
                "Expected catalog.schema or catalog.schema.table"
            )

        catalog, schema = parts[:2]

        catalog_rows = self._show_grants("CATALOG", catalog)
        schema_rows = self._show_grants(
            "SCHEMA", f"{catalog}.{schema}"
        )

        table_rows = []
        if len(parts) == 3:
            table_rows = self._show_grants("TABLE", resource)

        def permissions_for(rows):
            return [
                row.get("actiontype")
                for row in rows
                if (row.get("principal") or "").lower() == user.lower()
                and row.get("actiontype")
            ]

        return {
            "catalog": permissions_for(catalog_rows),
            "schema": permissions_for(schema_rows),
            "table": permissions_for(table_rows),
        }

    def check_permission(self, user, resource, permission):
        grants = self.get_user_permissions(user, resource)

        if permission == "USE CATALOG":
            return permission in grants["catalog"]

        if permission == "USE SCHEMA":
            return permission in grants["schema"]

        parts = resource.split(".")

        if len(parts) == 3:
            return permission in grants["table"]

        return permission in grants["schema"]

    def grant_permission(self, user, resource, permission):
        permission = permission.upper().strip()

        if permission not in self.ALLOWED_PERMISSIONS:
            raise ValueError(
                f"Permission is not allowlisted: {permission}"
            )

        if permission == "USE CATALOG":
            parts = self._resource_parts(
                resource, allowed_lengths=(1, 2, 3)
            )
            object_type = "CATALOG"
            target = parts[0]

        elif permission in {"USE SCHEMA", "CREATE TABLE"}:
            parts = self._resource_parts(resource)
            if len(parts) < 2:
                raise ValueError("Schema resource is required")

            object_type = "SCHEMA"
            target = f"{parts[0]}.{parts[1]}"

        else:
            parts = self._resource_parts(resource)
            if len(parts) != 3:
                raise ValueError(
                    f"{permission} requires a table resource"
                )
            object_type = "TABLE"
            target = ".".join(parts)

        principal = self._quote_principal(user)

        statement = (
            f"GRANT {permission} ON {object_type} "
            f"{target} TO {principal}"
        )

        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement)

        return True

    def verify_permission(self, user, resource, permission):
        return self.check_permission(
            user,
            resource,
            permission.upper().strip()
        )
