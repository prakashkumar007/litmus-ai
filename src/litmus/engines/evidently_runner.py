from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
import yaml
import pandas as pd
import os

from structlog import get_logger
from evidently import Report
from evidently.presets.drift import DataDriftPreset

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.s3_adapter import S3Adapter
from litmus.domain.models import Run

logger = get_logger()

class EvidentlyRunner:
    """
    Engine for executing Evidently Drift Detection.
    Leverages Snowflake Time Travel for reference data.
    """

    def __init__(self, snowflake_adapter: SnowflakeAdapter):
        self.db = snowflake_adapter

    def run_drift_check(self, run: Run, drift_yaml: str, target_table: str, output_dir: Optional[str] = None, s3_bucket: Optional[str] = None) -> Run:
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
            
            # Strategy: Always compare against Current Timestamp - 1 Time Unit (Default 1 Day)
            # This ensures stateless consistency (T vs T-1).
            
            # Fetch current data
            current_df = self._fetch_current_data(target_table)
            
            # Get config
            time_travel_days = config.get("time_travel_days", 0)
            time_travel_hours = config.get("time_travel_hours", 0)
            
            # Default to 1 day if neither is specified (T-1 Rule)
            if time_travel_days == 0 and time_travel_hours == 0:
                time_travel_days = 1
            
            if time_travel_days == 0 and time_travel_hours == 0:
                time_travel_days = 1
            
            logger.info("Using fixed drift time travel", days=time_travel_days, hours=time_travel_hours)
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
            
            # 7. Persistence (S3 or Local)
            html_report_name = f"drift_report_{run.run_id}.html"
            local_report_path = None
            
            # Always save locally first if output_dir
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
                local_report_path = os.path.join(output_dir, html_report_name)
                with open(local_report_path, "w") as f:
                    f.write(html_content)
                logger.info("Saved local HTML report", path=local_report_path)
            
             # Upload Logic
            report_url = ""
            if s3_bucket:
                # S3 Mode
                logger.info("Uploading report to S3", bucket=s3_bucket)
                s3 = S3Adapter(bucket_name=s3_bucket)
                s3_key = f"reports/{datetime.utcnow().strftime('%Y-%m-%d')}/{target_table}/drift/{html_report_name}"
                report_url = s3.upload_content(html_content, s3_key)
                run.report_stage_path = report_url

            # Update run status
            run.status = "passed"
            run.result_json = {"status": "completed"}
            run.report_stage_path = run.report_stage_path or ""
            run.execution_time_seconds = (datetime.utcnow() - run.created_at).total_seconds()
            
            logger.info("Drift Check Completed", status=run.status, report=run.report_stage_path)
            return run
            
        except Exception as e:
            logger.error("Drift Check Failed", error=str(e))
            run.status = "error"
            run.result_json = {"error": str(e)}
            return run

    def _fetch_current_data(self, table_name: str, limit: int = 10000) -> pd.DataFrame:
        """Fetch current data snapshot."""
        query = f"SELECT * FROM {table_name} LIMIT {limit}"
        query = f"SELECT * FROM {table_name} LIMIT {limit}"
        logger.debug("Fetching current data", query=query)
        
        data = self.db.execute(query)
        df = pd.DataFrame(data)
        
        # print(f"[DRIFT] Current data: {len(df)} rows")
        return df

    def _fetch_reference_data(self, table_name: str, days: int = 0, hours: int = 0, limit: int = 10000) -> pd.DataFrame:
        """Fetch historical data using Snowflake Time Travel."""
        # Calculate total offset in seconds
        offset_seconds = (days * 24 * 60 * 60) + (hours * 60 * 60)
        
        if offset_seconds == 0:
            raise ValueError("Time travel offset is 0 - cannot fetch reference data from current time")
        
        query = f"SELECT * FROM {table_name} AT(OFFSET => -{offset_seconds}) LIMIT {limit}"
        query = f"SELECT * FROM {table_name} AT(OFFSET => -{offset_seconds}) LIMIT {limit}"
        logger.debug("Fetching reference data", query=query)
        
        data = self.db.execute(query)
        df = pd.DataFrame(data)
        
        # print(f"[DRIFT] Reference data: {len(df)} rows")
        return df
