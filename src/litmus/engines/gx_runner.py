from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
import yaml
import great_expectations as gx
from great_expectations.checkpoint import Checkpoint
import os

from structlog import get_logger
from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.s3_adapter import S3Adapter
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
        password = config.get('password') or ""
        # Escape password if needed (basic)
        password = password.replace("@", "%40")
        
        connection_string = f"snowflake://{config['user']}:{password}@{config['account']}/{config['database']}/{config['schema']}?warehouse={config['warehouse']}&role={config['role']}"
        
        # Handle Key-Pair Auth via File (to bypass GX Pydantic serialization issues)
        pk_content = config.get("private_key")
        if pk_content:
            import stat
            
            # Create a localized key file. In ephemeral/stateless, /tmp is fine.
            # Using fixed path may cause collision if concurrent? PID based maybe?
            key_path = f"/tmp/snowflake_key_{os.getpid()}.pem"
            
            # Clean and write key
            raw_key = pk_content.strip()
            if raw_key.startswith('"') and raw_key.endswith('"'): raw_key = raw_key[1:-1]
            if raw_key.startswith("'") and raw_key.endswith("'"): raw_key = raw_key[1:-1]
            raw_key = raw_key.replace("\\n", "\n")
            
            with open(key_path, "w") as f:
                f.write(raw_key)
            os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR) # Secure it
            
            # Reconstruct conn string for Key Pair
            connection_string = f"snowflake://{config['user']}@{config['account']}/{config['database']}/{config['schema']}?warehouse={config['warehouse']}&role={config['role']}&private_key_file={key_path}"
            logger.info("Using Key-Pair Auth (File-based) for GX")
        else:
            logger.info("Using Password Auth for GX")
            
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

    def run_quality_check(self, run: Run, quality_yaml: str, target_table: str, output_dir: Optional[str] = None, s3_bucket: Optional[str] = None) -> Run:
        """
        Execute Quality Check.
        Supports Stateless (S3) and Stateful (Snowflake Stage/DB) modes.
        """
        logger.info("Starting Quality Check", run_id=str(run.run_id), table=target_table)
        
        try:
            # Parse YAML configuration
            config_data = yaml.safe_load(quality_yaml)
            suite_name = f"suite_{run.run_id}"
            
            # 1. Create/Reset Expectation Suite
            try:
                self.context.suites.delete(suite_name)
            except:
                pass
            
            suite = self.context.suites.add(gx.ExpectationSuite(name=suite_name))

            # 2. Add Expectations based on YAML rules
            assertions = config_data.get("rule_based_assertion", {}).get("assertions", [])
            if not assertions and "expectations" in config_data:
                 assertions = config_data["expectations"]

            for rule in assertions:
                col = rule.get("column")
                # Add validation logic (Mapping specific to internal YAML schema)
                if rule.get("check") == "unique":
                     suite.add_expectation(gx.expectations.ExpectColumnValuesToBeUnique(column=col))
                
                if rule.get("check_null") is False:
                     suite.add_expectation(gx.expectations.ExpectColumnValuesToNotBeNull(column=col))
                     
                if rule.get("check") == "range":
                    p = rule.get("parameters", {})
                    suite.add_expectation(gx.expectations.ExpectColumnValuesToBeBetween(
                        column=col, 
                        min_value=p.get("min_value"), 
                        max_value=p.get("max_value")
                    ))
                    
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
            
            # 4. Define Validation Definition
            batch_def_name = f"batch_def_{run.run_id}"
            try:
                # Cleanup old batch def if exists (ephemeral context implies memory but safe to check)
                 asset.delete_batch_definition(batch_def_name) 
            except: pass

            batch_def = asset.add_batch_definition_whole_table(batch_def_name)
            
            val_def_name = f"val_def_{run.run_id}"
            validation_definition = gx.ValidationDefinition(
                name=val_def_name,
                data=batch_def,
                suite=suite
            )
            validation_definition = self.context.validation_definitions.add(validation_definition)

            # 5. Define Checkpoint
            checkpoint_name = f"checkpoint_{run.run_id}"
            checkpoint_config = gx.Checkpoint(
                name=checkpoint_name,
                validation_definitions=[validation_definition]
            )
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

            # 7. Persistence (S3 or Snowflake)
            html_report_name = f"quality_report_{run.run_id}.html"
            local_report_path = None
            
            # Always save locally first if output_dir
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
                local_report_path = os.path.join(output_dir, html_report_name)
                with open(local_report_path, "w") as f:
                    f.write(html_content)
                logger.info("Saved local HTML report", path=local_report_path)
            
            # Upload Logic (Only S3 or Local)
            report_url = ""
            if s3_bucket:
                # S3 Mode
                logger.info("Uploading report to S3", bucket=s3_bucket)
                s3 = S3Adapter(bucket_name=s3_bucket)
                s3_key = f"reports/{datetime.utcnow().strftime('%Y-%m-%d')}/{target_table}/quality/{html_report_name}"
                report_url = s3.upload_content(html_content, s3_key)
                run.report_stage_path = report_url
            
            # Fallback/Edge Case: No S3 bucket provided and not CLI initiated.
            # We strictly avoid DB writes/stage uploads as per policy.
            # Report remains local (if output_dir set) or ephemeral.
            pass

            run.result_json = {"success": result.success, "report": run.report_stage_path}
            
            logger.info("Quality Check Completed", status=run.status, report=run.report_stage_path)
            return run
            
        except Exception as e:
            logger.error("Quality Check Failed", error=str(e))
            run.status = "error"
            run.result_json = {"error": str(e)}
            return run
