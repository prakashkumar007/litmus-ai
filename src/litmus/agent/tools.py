from typing import Any, Dict, List, Optional
import uuid
from structlog import get_logger

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.bedrock_adapter import BedrockAdapter

logger = get_logger()

class SchemaInspector:
    """
    Tool for the Agent to inspect Snowflake tables.
    Returns schema info (columns, types, constraints) as context for the LLM.
    """
    def __init__(self, db: SnowflakeAdapter):
        self.db = db

    def get_table_schema(self, table_name: str, database: Optional[str] = None, schema: Optional[str] = None) -> Dict[str, Any]:
        """
        Fetch column information for a table.
        Supports fully qualified names (e.g., DB.SCHEMA.TABLE).
        """
        # Helper to normalize identifiers (Uppercase if unquoted)
        def normalize(name):
            if not name: return None
            if name.startswith('"') and name.endswith('"'):
                return name.strip('"') # Keep case if quoted
            return name.upper() # Default to uppercase

        # Parse FQDN if provided
        parts = table_name.split(".")
        if len(parts) == 3:
            database, schema, table_name = parts
        elif len(parts) == 2:
            schema, table_name = parts
            
        # Resolve defaults if not provided
        # Use config defaults if missing (and normalize them too just in case)
        db_name = normalize(database) or normalize(self.db.config.get("database"))
        schema_name = normalize(schema) or normalize(self.db.config.get("schema"))
        table_name = normalize(table_name)

        logger.info("Inspecting Schema", db=db_name, schema=schema_name, table=table_name)
        
        query = f"""
        SELECT 
            COLUMN_NAME, 
            DATA_TYPE, 
            IS_NULLABLE, 
            COMMENT 
        FROM {db_name}.INFORMATION_SCHEMA.COLUMNS 
        WHERE TABLE_SCHEMA = '{schema_name}' 
          AND TABLE_NAME = '{table_name}'
        ORDER BY ORDINAL_POSITION
        """
        
        try:
            rows = self.db.execute(query)
            if not rows:
                return {"error": f"Table {table_name} not found or no columns."}
                
            return {
                "table": table_name,
                "database": db_name,
                "schema": schema_name,
                "columns": [
                    {
                        "name": r["COLUMN_NAME"],
                        "type": r["DATA_TYPE"],
                        "nullable": r["IS_NULLABLE"] == "YES"
                    } for r in rows
                ]
            }
        except Exception as e:
            logger.error("Schema Inspection Failed", error=str(e))
            return {"error": str(e)}

class ConfigGenerator:
    """
    Tool for drafting GX/Evidently YAML configurations using Bedrock.
    """
    def __init__(self, llm_client: Any):
        """
        Initialize with an LLM adapter (Bedrock or Ollama).
        Must implement invoke_model(prompt: str) -> str
        """
        self.llm = llm_client

    def _clean(self, response: str) -> str:
        """Strip markdown code fences."""
        cleaned = response.replace("```yaml", "").replace("```", "").strip()
        return cleaned
    
    def _parse_ddl_to_schema(self, ddl: str) -> Dict[str, Any]:
        """
        Parse CREATE TABLE DDL to extract schema information.
        Returns schema_info dict compatible with generate_quality_config/generate_drift_config.
        """
        import re
        
        # Extract table name
        table_match = re.search(r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([^\s(]+)', ddl, re.IGNORECASE)
        if not table_match:
            raise ValueError("Could not parse table name from DDL")
        
        table_name = table_match.group(1).strip()
        
        # Extract column definitions
        # Find content between first ( and last )
        paren_match = re.search(r'\((.*)\)', ddl, re.DOTALL)
        if not paren_match:
            raise ValueError("Could not parse column definitions from DDL")
        
        columns_text = paren_match.group(1)
        
        # Parse individual columns
        columns = []
        for line in columns_text.split(','):
            line = line.strip()
            if not line or line.upper().startswith(('PRIMARY KEY', 'FOREIGN KEY', 'CONSTRAINT', 'UNIQUE', 'CHECK')):
                continue
            
            # Parse column: name type [constraints]
            parts = line.split()
            if len(parts) >= 2:
                col_name = parts[0].strip('`"')
                col_type = parts[1].upper()
                
                # Check for NOT NULL
                nullable = 'NOT NULL' not in line.upper()
                
                columns.append({
                    "name": col_name,
                    "type": col_type,
                    "nullable": nullable
                })
        
        # Parse database and schema from table name if fully qualified
        name_parts = table_name.split('.')
        if len(name_parts) == 3:
            database, schema, table = name_parts
        elif len(name_parts) == 2:
            database = None
            schema, table = name_parts
        else:
            database = None
            schema = None
            table = table_name
        
        return {
            "table": table,
            "database": database or "UNKNOWN",
            "schema": schema or "UNKNOWN",
            "columns": columns
        }

    def generate_quality_config(self, schema_info: Dict[str, Any] = None, ddl: str = None) -> str:
        """
        Generate Great Expectations YAML based on schema or DDL.
        
        Args:
            schema_info: Schema dict from SchemaInspector (optional if ddl provided)
            ddl: CREATE TABLE DDL statement (optional if schema_info provided)
        """
        if ddl:
            schema_info = self._parse_ddl_to_schema(ddl)
        elif not schema_info:
            raise ValueError("Either schema_info or ddl must be provided")
        
        prompt = f"""
        You are a generic Data Quality Engineer.
        Generate a Great Expectations YAML configuration for the following table schema:
        {schema_info}
        
        Rules:
        1. For Numeric columns, add range checks if the name implies it (amount, price).
        2. For ID columns, check unique and not null.
        3. For Status columns, check expected values.
        
        Output ONLY the valid YAML string. No markdown block markers.
        """
        return self._clean(self.llm.invoke_model(prompt))

    def generate_drift_config(self, schema_info: Dict[str, Any] = None, ddl: str = None) -> str:
        """
        Generate Evidently Drift YAML based on schema or DDL.
        
        Args:
            schema_info: Schema dict from SchemaInspector (optional if ddl provided)
            ddl: CREATE TABLE DDL statement (optional if schema_info provided)
        """
        if ddl:
            schema_info = self._parse_ddl_to_schema(ddl)
        elif not schema_info:
            raise ValueError("Either schema_info or ddl must be provided")
        
        # Follows Evidently best practices for comprehensive drift monitoring.
        columns = schema_info.get("columns", [])
        
        # Build detailed column type information for the LLM
        column_details = []
        for col in columns:
            col_type = col.get("type", "").upper()
            col_name = col.get("name")
            nullable = col.get("nullable", False)
            
            # Classify column type for drift detection
            if any(t in col_type for t in ["INT", "FLOAT", "NUMBER", "DECIMAL", "DOUBLE"]):
                category = "numerical"
            elif any(t in col_type for t in ["VARCHAR", "CHAR", "TEXT", "STRING"]):
                category = "categorical"  # Can be text or categorical depending on cardinality
            elif any(t in col_type for t in ["DATE", "TIMESTAMP", "TIME"]):
                category = "datetime"
            elif "BOOLEAN" in col_type:
                category = "binary_categorical"
            else:
                category = "unknown"
            
            column_details.append({
                "name": col_name,
                "type": col_type,
                "category": category,
                "nullable": nullable
            })
        
        prompt = f"""You are an expert AIOps Engineer specializing in data drift detection with Evidently AI.

Generate a comprehensive Evidently Drift Detection YAML configuration for the following table schema:
{schema_info}

Column Details:
{column_details}

**CRITICAL REQUIREMENTS - Follow Evidently Best Practices:**

1. **Column-Level Drift Monitors** - Create monitors for EACH column based on type:
   - **Numerical columns**: Use 'distribution' type (applies K-S test, Wasserstein distance)
   - **Categorical columns**: Use 'category' type (applies Chi-squared test)
   - **Binary categorical** (2 values): Use 'category' type (applies proportion difference test)
   - **DateTime columns**: Monitor as numerical (timestamp) or categorical (date parts)

2. **Dataset-Level Drift**: Include a monitor to detect overall dataset drift (triggers if >50% of columns drift)

3. **Null Value Monitoring**: For nullable columns, add monitors to track changes in null percentage

4. **Statistical Test Selection**:
   - For numerical: Default K-S test is good for small datasets, consider PSI for large datasets
   - For categorical: Chi-squared test
   - Set appropriate thresholds (default 0.05 for p-value based tests)

5. **Time Travel Configuration**: 
   - **Primary**: System automatically uses the last successful run as reference (intelligent drift tracking)
   - **Fallback**: For the first run only, use time_travel_days or time_travel_hours
   - time_travel_days: for daily comparisons (e.g., 1, 7, 30)
   - time_travel_hours: for hourly comparisons (e.g., 1, 6, 12, 24)

**YAML Structure:**
```yaml
# Option 1: Daily time travel (recommended for most use cases)
time_travel_days: 1

# Option 2: Hourly time travel (for high-frequency monitoring)
# time_travel_hours: 1

column_mapping:
  numerical_features:
    - list_of_numerical_columns
  categorical_features:
    - list_of_categorical_columns
monitors:
  - name: dataset_drift
    type: dataset
    description: "Overall dataset drift detection"
  
  # For each numerical column:
  - name: column_name_distribution
    type: distribution
    column: column_name
    stattest: ks  # or wasserstein, psi
    threshold: 0.05
  
  # For each categorical column:
  - name: column_name_categories
    type: category
    column: column_name
    stattest: chisquare
    threshold: 0.05
  
  # For nullable columns:
  - name: column_name_nulls
    type: null_share
    column: column_name
```

**Output ONLY valid YAML. No markdown code fences. No explanations.**
"""
        return self._clean(self.llm.invoke_model(prompt))

class ConfigPublisher:
    """
    Tool to persist generated configurations to Snowflake.
    """
    def __init__(self, db: SnowflakeAdapter):
        self.db = db

    def publish(self, project_id: str, target_table: str, quality_yaml: str, drift_yaml: str) -> str:
        """
        Save configs to LITMUS_DATASETS table.
        Returns the generated dataset_id.
        """
        dataset_id = str(uuid.uuid4())
        
        schema_name = "CORE"
        query = f"""
        INSERT INTO {schema_name}.LITMUS_DATASETS (dataset_id, project_id, target_table, quality_yaml, drift_yaml, created_at)
        SELECT %s, %s, %s, %s, %s, CURRENT_TIMESTAMP()
        """
        
        try:
            logger.info("Publishing Config", target=target_table)
            self.db.execute(query, [dataset_id, project_id, target_table, quality_yaml, drift_yaml])
            return dataset_id
        except Exception as e:
            logger.error("Failed to publish config", error=str(e))
            raise RuntimeError(f"Config Persistence Failed: {e}")

class QualityCheckRunner:
    """
    Tool for the Agent to execute Great Expectations quality checks.
    Wraps GXRunner for LLM-callable interface.
    """
    def __init__(self, db: SnowflakeAdapter):
        from litmus.engines.gx_runner import GXRunner
        self.db = db
        self.runner = GXRunner(db)
    
    def run_check(self, dataset_id: str, output_dir: str = ".report") -> Dict[str, Any]:
        """
        Execute quality check for a dataset.
        
        Args:
            dataset_id: UUID of the dataset configuration
            output_dir: Directory to save reports
            
        Returns:
            Dict with status, report_path, and execution details
        """
        from litmus.domain.models import Run
        from uuid import uuid4
        
        try:
            # Fetch configuration
            schema_name = "CORE"
            query = f"SELECT quality_yaml, target_table FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
            rows = self.db.execute(query)
            
            if not rows:
                return {"error": f"Dataset {dataset_id} not found"}
            
            quality_yaml = rows[0]["QUALITY_YAML"]
            target_table = rows[0]["TARGET_TABLE"]
            
            # Create run object
            run = Run(
                run_id=uuid4(),
                dataset_id=dataset_id,
                run_type="quality",
                trigger_source="agent",
                status="running"
            )
            
            # Execute check
            result_run = self.runner.run_quality_check(run, quality_yaml, target_table, output_dir)
            
            return {
                "status": result_run.status,
                "run_id": str(result_run.run_id),
                "report_path": result_run.report_stage_path,
                "execution_time": result_run.execution_time_seconds,
                "result": result_run.result_json
            }
        except Exception as e:
            logger.error("Quality check failed", error=str(e))
            return {"error": str(e), "status": "error"}

class DriftCheckRunner:
    """
    Tool for the Agent to execute Evidently drift detection.
    Wraps EvidentlyRunner for LLM-callable interface.
    """
    def __init__(self, db: SnowflakeAdapter):
        from litmus.engines.evidently_runner import EvidentlyRunner
        self.db = db
        self.runner = EvidentlyRunner(db)
    
    def run_check(self, dataset_id: str, output_dir: str = ".report") -> Dict[str, Any]:
        """
        Execute drift check for a dataset.
        
        Args:
            dataset_id: UUID of the dataset configuration
            output_dir: Directory to save reports
            
        Returns:
            Dict with status, report_path, and execution details
        """
        from litmus.domain.models import Run
        from uuid import uuid4
        
        try:
            # Fetch configuration
            schema_name = "CORE"
            query = f"SELECT drift_yaml, target_table FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
            rows = self.db.execute(query)
            
            if not rows:
                return {"error": f"Dataset {dataset_id} not found"}
            
            drift_yaml = rows[0]["DRIFT_YAML"]
            target_table = rows[0]["TARGET_TABLE"]
            
            # Create run object
            run = Run(
                run_id=uuid4(),
                dataset_id=dataset_id,
                run_type="drift",
                trigger_source="agent",
                status="running"
            )
            
            # Execute check
            result_run = self.runner.run_drift_check(run, drift_yaml, target_table, output_dir)
            
            return {
                "status": result_run.status,
                "run_id": str(result_run.run_id),
                "report_path": result_run.report_stage_path,
                "execution_time": result_run.execution_time_seconds,
                "result": result_run.result_json
            }
        except Exception as e:
            logger.error("Drift check failed", error=str(e))
            return {"error": str(e), "status": "error"}
