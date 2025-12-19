from typing import Any, Dict, List, Optional, Union
import snowflake.connector
from snowflake.connector.cursor import SnowflakeCursor
from structlog import get_logger

logger = get_logger()

class SnowflakeAdapter:
    """
    Infrastructure adapter for interacting with Snowflake.
    Handles connection lifecycle and query execution.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize with connection config.
        Expected keys: account, user, password, role, warehouse, database, schema
        """
        self.config = config
        self._conn = None

    def get_private_key_object(self) -> Any:
        """Helper to load and parse the Private Key."""
        pk_content = self.config.get("private_key")
        if not pk_content:
            return None
            
        try:
            from cryptography.hazmat.backends import default_backend
            from cryptography.hazmat.primitives import serialization
            
            # Clean up key content
            pk_content = pk_content.strip()
            # Remove surrounding quotes if present (common in .env)
            if pk_content.startswith('"') and pk_content.endswith('"'):
                pk_content = pk_content[1:-1]
            elif pk_content.startswith("'") and pk_content.endswith("'"):
                pk_content = pk_content[1:-1]

            # Handle escaped newlines from .env (e.g. "Line1\nLine2")
            if "\\n" in pk_content:
                pk_content = pk_content.replace("\\n", "\n")

            pk_bytes = pk_content.encode('utf-8') if isinstance(pk_content, str) else pk_content
            
            return serialization.load_pem_private_key(
                pk_bytes,
                password=None, 
                backend=default_backend()
            )
        except Exception as e:
            logger.error("Failed to load private key", error=str(e))
            raise ValueError(f"Invalid Private Key format: {e}")

    def connect(self) -> None:
        """Establish connection to Snowflake."""
        if self._conn is None or self._conn.is_closed():
            logger.info("Connecting to Snowflake", account=self.config.get("account"))
            
            # Key-Pair Auth Logic
            private_key = self.get_private_key_object()
            if private_key:
                logger.info("Private Key loaded", key_size=private_key.key_size)

            try:
                # Debug logging for troubleshooting
                logger.info("Attempting Connection", 
                           user=self.config.get("user"), 
                           account=self.config.get("account"),
                           has_private_key=bool(private_key))
                           
                self._conn = snowflake.connector.connect(
                    account=self.config.get("account"),
                    user=self.config.get("user"),
                    private_key=private_key, # Pass the key object
                    role=self.config.get("role"),
                    warehouse=self.config.get("warehouse"),
                    database=self.config.get("database"),
                    schema=self.config.get("schema"),
                )
            except Exception as e:
                logger.error("Failed to connect to Snowflake", error=str(e))
                raise ConnectionError(f"Snowflake connection failed: {e}")

    def close(self) -> None:
        """Close the connection."""
        if self._conn and not self._conn.is_closed():
            self._conn.close()
            logger.info("Snowflake connection closed")

    def execute(self, query: str, params: Optional[Union[List, Dict]] = None) -> List[Dict[str, Any]]:
        """
        Execute a query and return results as a list of dictionaries.
        """
        self.connect()
        cursor = self._conn.cursor(snowflake.connector.DictCursor)
        try:
            logger.debug("Executing query", query=query[:200] + "..." if len(query) > 200 else query)
            cursor.execute(query, params)
            return cursor.fetchall()
        except Exception as e:
            # OWASP: Log the full error internally, but return a generic or safe error message if it exposes internals
            logger.error("Query execution failed", error=str(e)) 
            raise RuntimeError(f"Snowflake query execution failed. Check logs for details.") from e
        finally:
            cursor.close()

    def execute_ddl(self, ddl: str) -> None:
        """
        Execute a DDL statement. No return value expected.
        """
        self.connect()
        cursor = self._conn.cursor()
        try:
            # Support multiple statements if separated by check
            statements = [s.strip() for s in ddl.split(";") if s.strip()]
            for stmt in statements:
                logger.info("Executing DDL", statement=stmt[:50] + "...")
                cursor.execute(stmt)
        except Exception as e:
            logger.error("DDL execution failed", error=str(e))
        finally:
            cursor.close()

    def upload_string_to_stage(self, content: str, stage: str, filename: str) -> str:
        """
        Uploads string content to a Snowflake Stage via a temporary connection.
        Returns the absolute stage path of the file.
        """
        import os
        import tempfile
        
        self.connect()
        cursor = self._conn.cursor()
        
        try:
            # Create a localized temp file
            # Snowflake PUT only supports local files, not streams for some connectors
            with tempfile.NamedTemporaryFile(mode='w', delete=False, encoding='utf-8') as tmp_file:
                tmp_file.write(content)
                tmp_path = tmp_file.name
            
            # Normalize Stage Name
            stage = f"@{stage}" if not stage.startswith("@") else stage
            
            # Ensure stage exists (MVP: assume user/CLI setup reports stage, or just try)
            # Create stage if it doesn't exist. 
            # We strip the @ for the DDL.
            stage_name = stage.replace('@', '')
            self.execute_ddl(f"CREATE STAGE IF NOT EXISTS {stage_name}") 
            # Not creating implicitly to respect schema permissions - enabling for MVP robustness
            
            put_query = f"PUT file://{tmp_path} {stage}/{filename} AUTO_COMPRESS=FALSE OVERWRITE=TRUE"
            logger.info("Uploading artifact", query=put_query)
            
            cursor.execute(put_query)
            
            # Clean up
            os.remove(tmp_path)
            
            return f"{stage}/{filename}"
            
        except Exception as e:
            logger.error("Failed to upload artifact", error=str(e))
            # Don't crash main execution for report upload failure
            return ""
        finally:
            cursor.close()
