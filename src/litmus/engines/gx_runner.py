from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
import yaml
import great_expectations as gx
from great_expectations.checkpoint import Checkpoint
from great_expectations.core.batch import BatchRequest
from great_expectations.data_context import AbstractDataContext

from structlog import get_logger
from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.domain.models import Run

logger = get_logger()

class GXRunner:
    """
    Engine for executing Great Expectations Quality Checks.
    Uses Ephemeral Data Context for lightweight execution.
    """

    def __init__(self, snowflake_adapter: SnowflakeAdapter, context_root_dir: str = "/tmp/gx"):
        self.db = snowflake_adapter
        # Initialize Ephemeral Context (or File-based)
        self.context = gx.get_context(mode="ephemeral")
        
        # Add Snowflake Datasource using the adapter config
        self._setup_datasource()

    def _setup_datasource(self):
        """Register Snowflake Datasource in GX Context."""
        config = self.db.config
        
        # Base Connection String
        connection_string = f"snowflake://{config['user']}@{config['account']}/{config['database']}/{config['schema']}?warehouse={config['warehouse']}&role={config['role']}"
        
        # Handle Key-Pair Auth via File (to bypass GX Pydantic serialization issues)
        pk_content = config.get("private_key")
        if pk_content:
            import os
            import stat
            
            # Create a localized key file
            key_path = os.path.join("/tmp", f"snowflake_key_{run_id}.pem") if 'run_id' in locals() else "/tmp/snowflake_key.pem"
            
            # Clean and write key
            clean_key = self.db.get_private_key_object() # Validates key format first
            # We need the raw text to write to file, accessible via config extraction (re-using logic or just writing raw)
            # Simpler: Write the raw content from config (cleaned)
            
            # Re-clean using raw string manipulation for file writing
            raw_key = config.get("private_key", "").strip()
            if raw_key.startswith('"') and raw_key.endswith('"'): raw_key = raw_key[1:-1]
            if raw_key.startswith("'") and raw_key.endswith("'"): raw_key = raw_key[1:-1]
            raw_key = raw_key.replace("\\n", "\n")
            
            with open(key_path, "w") as f:
                f.write(raw_key)
            os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR) # Secure it
            
            # Append to URL
            from urllib.parse import quote_plus
            connection_string += f"&private_key_file={key_path}"
            logger.info("Using Key-Pair Auth (File-based) for GX")
        else:
            # Fallback to password
             connection_string = f"snowflake://{config['user']}:{config['password']}@{config['account']}/{config['database']}/{config['schema']}?warehouse={config['warehouse']}&role={config['role']}"
            
        datasource_name = "snowflake_db"
        try:
            # Using data_sources (GX 1.0+)
            self.context.data_sources.add_sql(
                name=datasource_name,
                connection_string=connection_string
            )
            logger.info("GX Snowflake Datasource Configured")
        except Exception as e:
            logger.error("Failed to setup GX datasource", error=str(e))
            raise e

    def run_quality_check(self, run: Run, quality_yaml: str, target_table: str, output_dir: Optional[str] = None) -> Run:
        """
        Execute Quality Check:
        1. Decode Expectation Suite (YAML).
        2. Create Suite & Expectations.
        3. Run Checkpoint.
        """
        logger.info("Starting Quality Check", run_id=str(run.run_id), table=target_table)
        
        try:
            # Parse YAML configuration
            config_data = yaml.safe_load(quality_yaml)
            suite_name = f"suite_{run.run_id}"
            
            # 1. Create/Reset Expectation Suite
            # GX 1.0+ logic
            try:
                self.context.suites.delete(suite_name)
            except:
                pass
            
            suite = self.context.suites.add(gx.ExpectationSuite(name=suite_name))

            # 2. Add Expectations based on YAML rules
            # The agent generates "rule_based_assertion" style. We map it to GX Expectations.
            # Simplified mapping for MVP
            assertions = config_data.get("rule_based_assertion", {}).get("assertions", [])
            if not assertions and "expectations" in config_data:
                 # Fallback if agent generated direct GX expectations
                 assertions = config_data["expectations"]

            for rule in assertions:
                col = rule.get("column")
                
                # Unique
                if rule.get("check") == "unique":
                     suite.add_expectation(gx.expectations.ExpectColumnValuesToBeUnique(column=col))
                
                # Not Null
                if rule.get("check_null") is False:
                     suite.add_expectation(gx.expectations.ExpectColumnValuesToNotBeNull(column=col))
                     
                # Range
                if rule.get("check") == "range":
                    p = rule.get("parameters", {})
                    suite.add_expectation(gx.expectations.ExpectColumnValuesToBeBetween(
                        column=col, 
                        min_value=p.get("min_value"), 
                        max_value=p.get("max_value")
                    ))
                    
                # Set (Status)
                if rule.get("check") == "in_set":
                    p = rule.get("parameters", {})
                    suite.add_expectation(gx.expectations.ExpectColumnValuesToBeInSet(
                        column=col,
                        value_set=p.get("values")
                    ))

            # 3. Get/Create Datasource Asset
            datasource = self.context.data_sources.get("snowflake_db")
            try:
                asset = datasource.get_asset(target_table)
            except LookupError:
                asset = datasource.add_table_asset(name=target_table, table_name=target_table)
            
            # 4. Define Validation Definition (GX 1.0+)
            # We need a Batch Definition first
            batch_def_name = f"batch_def_{run.run_id}"
            # Add a simple batch definition (whole table)
            batch_def = asset.add_batch_definition_whole_table(batch_def_name)
            
            # Define Validation Definition
            val_def_name = f"val_def_{run.run_id}"
            validation_definition = gx.ValidationDefinition(
                name=val_def_name,
                data=batch_def,
                suite=suite
            )
            # Register it
            validation_definition = self.context.validation_definitions.add(validation_definition)

            # 5. Define Checkpoint
            checkpoint_name = f"checkpoint_{run.run_id}"
            
            # Create Checkpoint Object
            checkpoint_config = gx.Checkpoint(
                name=checkpoint_name,
                validation_definitions=[validation_definition]
            )
            
            # Add or Update
            checkpoint = self.context.checkpoints.add_or_update(checkpoint_config)
            
            # 6. Run
            result = checkpoint.run()
            
            # Process Results
            if not result.success:
                run.status = "failed"
            else:
                run.status = "passed"
            
            # Extract validation result for HTML generation
            validation_result = None
            if hasattr(result, "run_results"):
                for key, val_res in result.run_results.items():
                    validation_result = val_res
                    break
            
            # Generate HTML Report
            html_content = ""
            try:
                from great_expectations.render.renderer import ValidationResultsPageRenderer
                from great_expectations.render.view import DefaultJinjaPageView
                
                if validation_result:
                    document_model = ValidationResultsPageRenderer().render(validation_result)
                    html_content = DefaultJinjaPageView().render(document_model)
                    logger.info("Generated GX HTML Report")
            except Exception as e:
                logger.error("Failed to generate GX HTML report", error=str(e))
                html_content = f"<html><body><h1>Error generating report</h1><p>{str(e)}</p></body></html>"

            # Save locally
            import os
            html_report_name = f"quality_report_{run.run_id}.html"
            
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
                local_path = os.path.join(output_dir, html_report_name)
                with open(local_path, "w") as f:
                    f.write(html_content)
                logger.info("Saved local HTML report", path=local_path)
            
            # Upload to Snowflake stage
            # Assuming we are running inside the LITMUS Snowflake environment
            db_name = self.db.config.get("database", "LITMUS")
            schema_name = "LITMUS"
            stage_path = f"{db_name}.{schema_name}.REPORTS"
            
            path = self.db.upload_string_to_stage(
                content=html_content,
                stage=stage_path,
                filename=f"quality/{html_report_name}"
            )
            run.report_stage_path = path
            run.result_json = {"success": result.success}
            
            # Save run to database
            self._save_run(run)
            
            logger.info("Quality Check Completed", status=run.status, report=path)
            return run

        except Exception as e:
            logger.error("Quality Check Failed", error=str(e))
            run.status = "error"
            run.result_json = {"error": str(e)}
            self._save_run(run)  # Save even on error
            return run
    
    def _save_run(self, run: Run):
        """Persist run record to LITMUS_RUNS table."""
        try:
            import json
            
            # Convert result_json to JSON string
            result_json_str = json.dumps(run.result_json) if run.result_json else '{}'
            
            schema_name = "LITMUS"
            query = f"""
            INSERT INTO {schema_name}.RUNS (
                run_id, dataset_id, run_type, status, 
                result_json, execution_time_seconds, report_url, created_at
            ) 
            SELECT 
                '{str(run.run_id)}',
                '{str(run.dataset_id)}',
                '{run.run_type}',
                '{run.status}',
                PARSE_JSON('{result_json_str.replace("'", "''")}'),
                {run.execution_time_seconds or 0},
                '{run.report_stage_path or ''}',
                '{run.created_at.isoformat()}'::TIMESTAMP_NTZ
            """
            
            self.db.execute(query)
            logger.info("Saved run to database", run_id=str(run.run_id))
        except Exception as e:
            logger.error("Failed to save run to database", error=str(e), run_id=str(run.run_id))
            # Don't fail the entire run if persistence fails
