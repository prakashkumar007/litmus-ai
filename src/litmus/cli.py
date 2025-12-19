"""
Litmus CLI Entry Point.
Provides commands for generating configurations and executing validation projects.
"""
import os
import yaml
from pathlib import Path
from structlog import get_logger
import uuid
import typer
from typing import Optional

# Load env vars (for legacy support if .env exists)
from dotenv import load_dotenv
load_dotenv()

from litmus.infra.config import load_config
from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.s3_adapter import S3Adapter
from litmus.engines.evidently_runner import EvidentlyRunner
from litmus.engines.gx_runner import GXRunner
from litmus.domain.models import Run

app = typer.Typer(help="Litmus: Agentic DataOps CLI")
logger = get_logger()

# Global Config
LITMUS_CONFIG = {}

def get_adapter():
    """Helper to init adapter from litmus.yml config."""
    # Ensure config is loaded
    if not LITMUS_CONFIG:
        load_global_config()
        
    snow_config = LITMUS_CONFIG.get("snowflake", {})
    if not snow_config.get("account"):
        typer.secho("❌ Missing Snowflake configuration. Please populate litmus.yml", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    return SnowflakeAdapter(snow_config)

def load_global_config():
    global LITMUS_CONFIG
    LITMUS_CONFIG = load_config("litmus.yml")

@app.callback()
def main_callback():
    """Load configuration on startup."""
    load_global_config()

# --- VALIDATION GUARDRAILS ---
def validate_output_dir(path: str):
    """
    Security Guardrail: Ensure path is within .litmus/ directory.
    """
    abs_path = os.path.abspath(path)
    # Assume .litmus is at CWD/.litmus
    allowed_root = os.path.abspath(".litmus")
    
    # Check if path is inside allowed_root
    if not str(abs_path).startswith(str(allowed_root)):
        # Provide a specific exception message
        typer.secho(f"SECURITY ERROR: Write access denied to {path}.", fg=typer.colors.RED)
        typer.secho(f"Guardrail: Litmus CLI can only write to {allowed_root}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

@app.command()
def generate_config(
    table_name: str = typer.Option(..., help="Table name to generate config for"),
    output_dir: str = typer.Option(".litmus", help="Root logic directory (Default: .litmus)")
):
    """
    Generate Quality and Drift YAML configurations using LLM.
    Writes to .litmus/<TABLE_NAME>/quality.yaml and drift.yaml.
    """
    adapter = get_adapter()
    
    # 1. Resolve Target Directory
    target_dir = os.path.join(output_dir, table_name)
    validate_output_dir(target_dir) # Security Check
    
    os.makedirs(target_dir, exist_ok=True)
    
    # 2. Init Agent Tools
    # Determine LLM Provider from Config
    agent_config = LITMUS_CONFIG.get("agent", {})
    provider = agent_config.get("provider", "bedrock").lower()
    
    if provider == "ollama":
        from litmus.infra.ollama_adapter import OllamaAdapter
        llm = OllamaAdapter() # Make sure to pass model if needed
    else:
        from litmus.infra.bedrock_adapter import BedrockAdapter
        llm = BedrockAdapter()

    from litmus.agent.tools import SchemaInspector, ConfigGenerator
    inspector = SchemaInspector(adapter)
    generator = ConfigGenerator(llm)
    
    typer.echo(f"🔍 Inspecting table {table_name}...")
    schema = inspector.get_table_schema(table_name)
    
    if "error" in schema:
        typer.secho(f"❌ Error inspecting table: {schema['error']}", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    typer.echo(f"🤖 Generating configurations using {provider}...")
    
    # Generate
    quality_yaml = generator.generate_quality_config(schema_info=schema)
    drift_yaml = generator.generate_drift_config(schema_info=schema)
    
    # Write Files
    q_path = os.path.join(target_dir, "quality.yaml")
    d_path = os.path.join(target_dir, "drift.yaml")
    
    with open(q_path, "w") as f:
        f.write(quality_yaml)
    
    with open(d_path, "w") as f:
        f.write(drift_yaml)
        
    typer.secho(f"✅ Generated configs in {target_dir}", fg=typer.colors.GREEN)


@app.command()
def run_project(
    local_dir: str = typer.Option(".litmus", help="Root directory containing table configs"),
    report_bucket: Optional[str] = typer.Option(None, help="S3 Bucket to upload reports")
):
    """
    Run all checks found in the local directory.
    Scans for .litmus/<TABLE>/quality.yaml and drift.yaml
    """
    config_report_bucket = LITMUS_CONFIG.get("storage", {}).get("bucket")
    bucket = report_bucket or config_report_bucket
    
    # Find all table directories
    root_path = Path(local_dir)
    if not root_path.exists():
         typer.secho(f"❌ Directory {local_dir} not found.", fg=typer.colors.RED)
         raise typer.Exit(code=1)
    
    # Iterate subdirectories
    table_dirs = [f for f in root_path.iterdir() if f.is_dir()]
    
    if not table_dirs:
        typer.secho(f"⚠️ No table directories found in {local_dir}", fg=typer.colors.YELLOW)
        return

    failed_tables = []
    
    for table_dir in table_dirs:
        table_name = table_dir.name
        typer.secho(f"\n🚀 Processing Table: {table_name}", fg=typer.colors.BLUE, bold=True)
        
        q_path = table_dir / "quality.yaml"
        d_path = table_dir / "drift.yaml"
        
        # Run Quality
        if q_path.exists():
            try:
                _execute_quality(table_name, str(q_path), bucket)
            except Exception as e:
                typer.secho(f"❌ Quality Check Failed for {table_name}: {e}", fg=typer.colors.RED)
                failed_tables.append(f"{table_name} (Quality)")

        # Run Drift
        if d_path.exists():
            try:
                 _execute_drift(table_name, str(d_path), bucket)
            except Exception as e:
                typer.secho(f"❌ Drift Check Failed for {table_name}: {e}", fg=typer.colors.RED)
                failed_tables.append(f"{table_name} (Drift)")
                
    if failed_tables:
        typer.secho(f"\n❌ Project Run Failed. Issues in: {', '.join(failed_tables)}", fg=typer.colors.RED, bold=True)
        raise typer.Exit(code=1)
    else:
        typer.secho(f"\n✅ All Checks Passed!", fg=typer.colors.GREEN, bold=True)

def _create_empty_run(table_name: str, run_type: str, trigger_source: str = "cli") -> Run:
    """Helper to create a standard Run object."""
    return Run(
        run_id=uuid.uuid4(),
        dataset_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        target_table=table_name,
        target_database="", 
        target_schema="",
        run_type=run_type,
        trigger_source=trigger_source,
        status="running"
    )

def _execute_quality(table_name: str, config_path: str, bucket: Optional[str]):
    adapter = get_adapter()
    runner = GXRunner(adapter)
    
    with open(config_path, "r") as f:
        config_content = f.read()

    with open(config_path, "r") as f:
        config_content = f.read()

    run_record = _create_empty_run(table_name, "quality")
    
    # Output to local temp then upload
    output_dir = f".report/{table_name}/quality"
    
    result = runner.run_quality_check(
        run=run_record, 
        quality_yaml=config_content, 
        target_table=table_name, 
        output_dir=output_dir,
        s3_bucket=bucket # Pass bucket
    )
    
    if result.status != "passed":
        raise Exception(f"Validation Failed: {result.result_json}")
    else:
        typer.secho(f"  ✅ Quality Check Passed", fg=typer.colors.GREEN)

def _execute_drift(table_name: str, config_path: str, bucket: Optional[str]):
    adapter = get_adapter()
    runner = EvidentlyRunner(adapter)
    
    with open(config_path, "r") as f:
        config_content = f.read()

    with open(config_path, "r") as f:
        config_content = f.read()

    run_record = _create_empty_run(table_name, "drift")
    
    output_dir = f".report/{table_name}/drift"
    
    result = runner.run_drift_check(
        run=run_record, 
        drift_yaml=config_content, 
        target_table=table_name, 
        output_dir=output_dir,
        s3_bucket=bucket
    )
    
    if result.status != "passed":
        raise Exception(f"Drift Detected: {result.result_json}")
    else:
        typer.secho(f"  ✅ Drift Check Passed", fg=typer.colors.GREEN)

@app.command()
def run_quality(
    config_file: str = typer.Option(..., help="Path to local quality.yaml"),
    table_name: str = typer.Option(..., help="Target table name"),
    report_bucket: Optional[str] = typer.Option(None, help="S3 Bucket")
):
    """Single File Quality Check."""
    config_report_bucket = LITMUS_CONFIG.get("storage", {}).get("bucket")
    bucket = report_bucket or config_report_bucket
    
    try:
        _execute_quality(table_name, config_file, bucket)
    except Exception as e:
        typer.secho(f"Failed: {e}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

@app.command()
def run_drift(
    config_file: str = typer.Option(..., help="Path to local drift.yaml"),
    table_name: str = typer.Option(..., help="Target table name"),
    report_bucket: Optional[str] = typer.Option(None, help="S3 Bucket")
):
    """Single File Drift Check."""
    config_report_bucket = LITMUS_CONFIG.get("storage", {}).get("bucket")
    bucket = report_bucket or config_report_bucket
    
    try:
        _execute_drift(table_name, config_file, bucket)
    except Exception as e:
        typer.secho(f"Failed: {e}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

if __name__ == "__main__":
    app()
