
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
import yaml
import pandas as pd

from structlog import get_logger
from evidently import Report
from evidently.presets.drift import DataDriftPreset

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.domain.models import Run

logger = get_logger()

class EvidentlyRunner:
    """
    Engine for executing Evidently Drift Detection.
    Leverages Snowflake Time Travel for reference data.
    """

    def __init__(self, snowflake_adapter: SnowflakeAdapter):
        self.db = snowflake_adapter

    def run_drift_check(self, run: Run, drift_yaml: str, target_table: str, output_dir: Optional[str] = None) -> Run:
        """
        Execute drift check workflow:
        1. Parse YAML config.
        2. Fetch Current Data.
        3. Fetch Reference Data (via AT OFFSET).
        4. Run Report.
        5. Return updated Run object.
        """
        logger.info("Starting Drift Check", run_id=str(run.run_id), table=target_table)
        
        try:
            config = yaml.safe_load(drift_yaml)
            
            # Strategy: Use last successful run's timestamp as reference point
            # This creates a continuous drift monitoring chain
            last_run_timestamp = self._get_last_run_timestamp(run.dataset_id)
            
            # Fetch current data
            current_df = self._fetch_current_data(target_table)
            
            if last_run_timestamp:
                # Use data from the last run time as reference
                # This compares "now" vs "when we last checked"
                reference_df = self._fetch_reference_data_at_timestamp(target_table, last_run_timestamp)
                print(f"[DRIFT] Using last run as reference baseline: {last_run_timestamp}")
            else:
                # First run - use configured time travel
                time_travel_days = config.get("time_travel_days", 0)
                time_travel_hours = config.get("time_travel_hours", 0)
                
                # Default to 1 day if neither is specified
                if time_travel_days == 0 and time_travel_hours == 0:
                    time_travel_days = 1
                
                print(f"[DRIFT] First run - using time travel: {time_travel_days} days, {time_travel_hours} hours")
                reference_df = self._fetch_reference_data(target_table, days=time_travel_days, hours=time_travel_hours)
            
            if current_df.empty:
                logger.warning("Current data is empty. Skipping drift check.")
                run.status = "failed"
                run.result_json = {"error": "Current dataset is empty."}
                return run
            
            logger.info("Data fetched", current_shape=current_df.shape, reference_shape=reference_df.shape)

            if reference_df.empty:
                logger.warning("Reference data is empty.")
                run.status = "failed"
                run.result_json = {"error": "Reference dataset is empty."}
                return run
            
            
            # Run Evidently and generate HTML report
            report = Report(metrics=[DataDriftPreset()])
            drift_snapshot = report.run(reference_data=reference_df, current_data=current_df)
            
            # Generate HTML report
            html_content = drift_snapshot.get_html_str(as_iframe=False)
            logger.info("Generated Evidently HTML report", size_bytes=len(html_content))
            
            # Save locally
            report_name = f"drift_report_{run.run_id}.html"
            if output_dir:
                import os
                os.makedirs(output_dir, exist_ok=True)
                local_path = os.path.join(output_dir, report_name)
                with open(local_path, "w") as f:
                    f.write(html_content)
                logger.info("Saved local report", path=local_path)

            # Upload to Snowflake stage
            db_name = self.db.config.get("database", "LITMUS")
            schema_name = "CORE"
            stage_path = f"{db_name}.{schema_name}.REPORTS"
            
            path = self.db.upload_string_to_stage(
                content=html_content,
                stage=stage_path,
                filename=f"drift/{report_name}"
            )
            
            # Update run status
            run.status = "passed"
            run.result_json = {"status": "completed"}
            run.report_stage_path = path
            run.execution_time_seconds = (datetime.utcnow() - run.created_at).total_seconds()
            
            # Save run to database
            self._save_run(run)
            
            logger.info("Drift Check Completed", status=run.status, report=path)
            return run
            
        except Exception as e:
            logger.error("Drift Check Failed", error=str(e))
            run.status = "error"
            run.result_json = {"error": str(e)}
            return run

    def _fetch_current_data(self, table_name: str, limit: int = 10000) -> pd.DataFrame:
        """Fetch current data snapshot."""
        query = f"SELECT * FROM {table_name} LIMIT {limit}"
        print(f"[DRIFT] Fetching current data with query: {query}")
        
        data = self.db.execute(query)
        df = pd.DataFrame(data)
        
        print(f"[DRIFT] Current data: {len(df)} rows")
        if not df.empty:
            print(f"[DRIFT] Current columns: {list(df.columns)}")
            print(f"[DRIFT] Current sample (first row): {df.iloc[0].to_dict()}")
        
        return df

    def _fetch_reference_data(self, table_name: str, days: int = 0, hours: int = 0, limit: int = 10000) -> pd.DataFrame:
        """Fetch historical data using Snowflake Time Travel."""
        # Calculate total offset in seconds
        offset_seconds = (days * 24 * 60 * 60) + (hours * 60 * 60)
        
        if offset_seconds == 0:
            raise ValueError("Time travel offset is 0 - cannot fetch reference data from current time")
        
        query = f"SELECT * FROM {table_name} AT(OFFSET => -{offset_seconds}) LIMIT {limit}"
        print(f"[DRIFT] Fetching reference data with query: {query}")
        print(f"[DRIFT] Time travel: {days} days, {hours} hours = {offset_seconds} seconds back")
        
        data = self.db.execute(query)
        df = pd.DataFrame(data)
        
        print(f"[DRIFT] Reference data: {len(df)} rows")
        if not df.empty:
            print(f"[DRIFT] Reference columns: {list(df.columns)}")
            print(f"[DRIFT] Reference sample (first row): {df.iloc[0].to_dict()}")
        
        return df

    def _get_last_run_timestamp(self, dataset_id: str):
        """Get the timestamp of the last successful run for this dataset."""
        try:
            schema_name = "CORE"
            query = f"""
            SELECT created_at 
            FROM {schema_name}.LITMUS_RUNS 
            WHERE dataset_id = '{dataset_id}' 
              AND run_type = 'drift'
              AND status = 'passed'
            ORDER BY created_at DESC 
            LIMIT 1
            """
            rows = self.db.execute(query)
            if rows and len(rows) > 0:
                return rows[0]['CREATED_AT']
            return None
        except Exception as e:
            logger.warning("Failed to get last run timestamp", error=str(e))
            return None
    
    
    def _fetch_reference_data_at_timestamp(self, table_name: str, timestamp, limit: int = 10000) -> pd.DataFrame:
        """
        Fetch reference data at the last successful run timestamp.
        This provides the baseline for drift comparison.
        """
        if isinstance(timestamp, str):
            from datetime import datetime
            timestamp = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        
        query = f"SELECT * FROM {table_name} AT(TIMESTAMP => '{timestamp.isoformat()}'::TIMESTAMP_LTZ) LIMIT {limit}"
        print(f"[DRIFT] Fetching reference data at last run timestamp: {timestamp}")
        print(f"[DRIFT] Reference query: {query}")
        
        try:
            data = self.db.execute(query)
            df = pd.DataFrame(data)
            
            print(f"[DRIFT] Reference data: {len(df)} rows")
            if not df.empty:
                print(f"[DRIFT] Reference sample (first row): {df.iloc[0].to_dict()}")
            
            return df
        except Exception as e:
            error_msg = str(e)
            print(f"[DRIFT] ERROR fetching reference data: {error_msg}")
            raise RuntimeError(f"Failed to fetch reference data at timestamp {timestamp}: {error_msg}")
    
    def _save_run(self, run: Run):
        """Persist run record to LITMUS_RUNS table."""
        try:
            import json
            
            # Convert result_json to JSON string
            result_json_str = json.dumps(run.result_json) if run.result_json else '{}'
            
            schema_name = "CORE"
            query = f"""
            INSERT INTO {schema_name}.LITMUS_RUNS (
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
