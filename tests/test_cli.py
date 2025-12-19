import pytest
from typer.testing import CliRunner
from unittest.mock import patch, MagicMock
from litmus.cli import app, validate_output_dir
import typer
import os

runner = CliRunner()

def test_validate_output_dir_success():
    # Should pass for local paths in cwd
    with patch("os.path.abspath") as mock_abs:
        # Mocking to simulate safe path
        mock_abs.side_effect = lambda x: f"/safe/root/{x}" if x == ".litmus" else f"/safe/root/.litmus/{x}"
        validate_output_dir("test_table") 

def test_validate_output_dir_failure():
    # Should fail for path traversal
    with pytest.raises(typer.Exit):
         validate_output_dir("../outside_world")

@patch("litmus.cli.get_adapter")
@patch("litmus.agent.tools.ConfigGenerator")
@patch("litmus.agent.tools.SchemaInspector")
def test_generate_config(mock_inspector_cls, mock_generator_cls, mock_get_adapter, tmp_path):
    # Setup Mocks
    mock_adapter = MagicMock()
    mock_get_adapter.return_value = mock_adapter
    
    inspector_instance = mock_inspector_cls.return_value
    inspector_instance.get_table_schema.return_value = {"columns": []}
    
    generator_instance = mock_generator_cls.return_value
    generator_instance.generate_quality_config.return_value = "expectations: []"
    generator_instance.generate_drift_config.return_value = "drift: []"

    # Change CWD to tmp_path for isolation
    with patch.object(os, 'getcwd', return_value=str(tmp_path)):
        # Must patch where .litmus abs path checks happen if strict
        # For unit test, we might bypass the rigorous path check or mock os.path.abspath
        # But simpler: use a valid relative path
        
        result = runner.invoke(app, ["generate_config", "--table-name", "TEST_TABLE", "--output-dir", ".litmus"])
        
        if result.exit_code != 0:
            print(f"CLI Error: {result.stdout}")
            print(f"Exception: {result.exception}")
            
        assert result.exit_code == 0
        assert "Generated configs" in result.stdout

@patch("litmus.cli.get_adapter")
def test_run_project_no_dir(mock_get_adapter):
    # Fails if dir doesn't exist
    result = runner.invoke(app, ["run_project", "--local-dir", "non_existent_dir"])
    if result.exit_code != 1:
        print(f"CLI Run Error: {result.exit_code}, Output: {result.stdout}")
    assert result.exit_code == 1
    assert "not found" in result.stdout
