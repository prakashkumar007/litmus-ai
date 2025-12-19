from typing import Any, Dict, List, Optional
from structlog import get_logger
import json

logger = get_logger()

class SchemaInspector:
    """
    Inspects Snowflake table schema to provide context for LLM.
    """
    def __init__(self, adapter):
        self.db = adapter

    def get_table_schema(self, table_name: str) -> Dict[str, Any]:
        """
        Fetch schema information for a table.
        Returns: {columns: [...], error: str}
        """
        try:
            # Describe Table
            query = f"DESC TABLE {table_name}"
            rows = self.db.execute(query)
            
            columns = []
            for row in rows:
                columns.append({
                    "name": row['name'],
                    "type": row['type'],
                    "null?": row['null?']
                })
                
            # Basic stats logic (optional, for MVP just definitions)
            # could query row count
            count_res = self.db.execute(f"SELECT COUNT(*) as CNT FROM {table_name}")
            row_count = count_res[0]['CNT'] if count_res else 0
            
            return {
                "table": table_name,
                "row_count": row_count,
                "columns": columns
            }
        except Exception as e:
            logger.error("Schema Inspection Failed", error=str(e))
            return {"error": str(e)}

class ConfigGenerator:
    """
    Uses LLM to generate Quality and Drift configurations.
    """
    def __init__(self, llm_adapter):
        self.llm = llm_adapter

    def generate_quality_config(self, schema_info: Optional[Dict] = None, ddl: Optional[str] = None) -> str:
        """
        Generate Great Expectations YAML config.
        """
        context_str = ""
        if ddl:
            context_str = f"DDL:\n{ddl}"
        elif schema_info:
            context_str = f"Schema Info:\n{json.dumps(schema_info, indent=2)}"
        
        prompt = f"""
        You are a Data Quality Engineer. Generate a Great Expectations (GX) YAML configuration for the following table.
        
        Context:
        {context_str}
        
        Requirements:
        1. Output ONLY valid YAML. No markdown code blocks, no explanations.
        2. Define at least 3 reasonable expectations based on column types (e.g., unique IDs, not null timestamps, value ranges).
        3. Use the following structure:
        
        expectations:
          - column: <col_name>
            check: <type, e.g. unique, range, in_set>
            check_null: false # if needed
            parameters:
              min_value: 0
              max_value: 100
              values: ["A", "B"]

        """
        return self.llm.generate(prompt)

    def generate_drift_config(self, schema_info: Optional[Dict] = None, ddl: Optional[str] = None) -> str:
        """
        Generate Evidently Drift YAML config.
        """
        prompt = f"""
        Generate an Evidently Drift YAML configuration.
        
        Requirements:
        1. Output ONLY valid YAML.
        2. Default to using a standard drift preset.
        3. Structure:
        
        time_travel_days: 1
        time_travel_hours: 0
        """
        return self.llm.generate(prompt)
