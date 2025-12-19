import pytest
from unittest.mock import MagicMock, patch
from litmus.engines.gx_runner import GXRunner
from litmus.engines.evidently_runner import EvidentlyRunner
from litmus.domain.models import Run
import pandas as pd
import uuid

# --- GX RUNNER TESTS ---

def test_gx_runner_init(mock_snowflake_adapter):
    with patch("great_expectations.get_context") as mock_get_context:
        runner = GXRunner(mock_snowflake_adapter)
        
        # Verify datasource add
        mock_context = mock_get_context.return_value
        mock_context.data_sources.add_sql.assert_called_once()
        args = mock_context.data_sources.add_sql.call_args[1]
        assert "snowflake://" in args["connection_string"]

def test_gx_runner_quality_check(mock_snowflake_adapter):
    with patch("great_expectations.get_context") as mock_get_context:
        runner = GXRunner(mock_snowflake_adapter)
        context = mock_get_context.return_value
        
        # Mock Checkpoint Run
        checkpoint_mock = MagicMock()
        context.checkpoints.add_or_update.return_value = checkpoint_mock
        
        # Mock Result Object
        result_mock = MagicMock()
        result_mock.success = True
        result_mock.run_results = {} # Mock empty dict to avoid AttributeError
        checkpoint_mock.run.return_value = result_mock
        
        run = Run(run_id=uuid.uuid4(), dataset_id=uuid.uuid4(), project_id=uuid.uuid4(), 
                 target_table="TEST", target_database="", target_schema="", 
                 run_type="quality", trigger_source="test", status="running")
        
        result = runner.run_quality_check(run, "expectations: []", "TEST")
        
        if result.status != "passed":
            print(f"GX Runner Error: {result.result_json}")
        
        assert result.status == "passed"

# --- EVIDENTLY RUNNER TESTS ---

def test_evidently_runner_drift_check(mock_snowflake_adapter):
    runner = EvidentlyRunner(mock_snowflake_adapter)
    
    # Mock data return
    df_current = pd.DataFrame({"col1": [1, 2, 3]})
    df_ref = pd.DataFrame({"col1": [1, 2, 3]})
    
    # Mock execute to return list of dicts for DataFrame
    # First call: current, Second call: reference
    mock_snowflake_adapter.execute.side_effect = [
        [{"col1": 1}, {"col1": 2}], # Current
        [{"col1": 1}, {"col1": 2}]  # Reference
    ]
    
    with patch("litmus.engines.evidently_runner.Report") as mock_report:
        mock_report_instance = mock_report.return_value
        mock_report_instance.get_html_str.return_value = "<html></html>"
        
        run = Run(run_id=uuid.uuid4(), dataset_id=uuid.uuid4(), project_id=uuid.uuid4(), 
                 target_table="TEST", target_database="", target_schema="", 
                 run_type="drift", trigger_source="test", status="running")
                 
        result = runner.run_drift_check(run, "time_travel_days: 1", "TEST")
        
        assert result.status == "passed"
        assert mock_snowflake_adapter.execute.call_count == 2
        
        # Verify Time Travel Query
        calls = mock_snowflake_adapter.execute.call_args_list
        ref_query = calls[1][0][0] # 2nd call, 1st arg
        assert "AT(OFFSET => -86400)" in ref_query # 1 day in seconds

def test_evidently_runner_empty_data(mock_snowflake_adapter):
    runner = EvidentlyRunner(mock_snowflake_adapter)
    # Return empty list
    mock_snowflake_adapter.execute.return_value = []
    
    run = Run(run_id=uuid.uuid4(), dataset_id=uuid.uuid4(), project_id=uuid.uuid4(), 
                 target_table="TEST", target_database="", target_schema="", 
                 run_type="drift", trigger_source="test", status="running")
                 
    result = runner.run_drift_check(run, "time_travel_days: 1", "TEST")
    
    assert result.status == "failed"
    assert "empty" in result.result_json["error"]
