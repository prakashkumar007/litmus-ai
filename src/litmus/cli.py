import typer
from typing import Optional
from typing_extensions import Annotated
import os
import yaml
from dotenv import load_dotenv
from structlog import get_logger

# Load env vars
load_dotenv()

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.engines.evidently_runner import EvidentlyRunner
from litmus.engines.gx_runner import GXRunner
from litmus.domain.models import Run

app = typer.Typer(help="Litmus: Agentic DataOps CLI")
logger = get_logger()

def get_snowflake_adapter():
    """Helper to init adapter from env vars."""
    config = {
        "account": os.getenv("SNOWFLAKE_ACCOUNT"),
        "user": os.getenv("SNOWFLAKE_USER"),
        "private_key": os.getenv("SNOWFLAKE_PRIVATE_KEY"), # New for KeyPair Auth
        "password": os.getenv("SNOWFLAKE_PASSWORD"),       # Fallback
        "role": os.getenv("SNOWFLAKE_ROLE"),
        "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE"),
        "database": os.getenv("SNOWFLAKE_DATABASE"),
        "schema": os.getenv("SNOWFLAKE_SCHEMA"),
    }
    # Validate critical keys in prod
    return SnowflakeAdapter(config)

@app.command()
def init_schema():
    """Initialize Snowflake schema (tables, stages)."""
    adapter = get_snowflake_adapter()
    
    # Get path to schema.sql in resources directory
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    schema_path = os.path.join(project_root, "resources", "schema.sql")
    if not os.path.exists(schema_path):
        typer.secho(f"❌ Schema file not found at {schema_path}", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    with open(schema_path, "r") as f:
        ddl = f.read()
        
    typer.echo("Initializing Snowflake Schema...")
    try:
        adapter.execute_ddl(ddl)
        typer.secho("✅ Schema created successfully.", fg=typer.colors.GREEN)
    except Exception as e:
        typer.secho(f"❌ Setup failed: {e}", fg=typer.colors.RED)


@app.command()
def run_quality(
    dataset_id: str = typer.Option(..., help="UUID of the dataset"),
    suite: Optional[str] = typer.Option(None, help="Optional specific suite"),
    output_dir: str = typer.Option("./.report", help="Directory to save local report")
):
    """Run Great Expectations Quality Check."""
    logger.info("CLI: Starting Quality Check", dataset_id=dataset_id)
    
    adapter = get_snowflake_adapter()
    runner = GXRunner(adapter)
    
    db = get_snowflake_adapter()
    schema_name = "CORE"
    query = f"SELECT quality_yaml, target_table FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
    rows = db.execute(query)
    
    if not rows:
        typer.secho(f"❌ Dataset {dataset_id} not found in {schema_name}.LITMUS_DATASETS", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    quality_yaml = rows[0]["QUALITY_YAML"]
# ... (Skipping unchanged lines)
    if not rows:
        typer.secho(f"❌ Dataset {dataset_id} not found", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    drift_yaml = rows[0]["DRIFT_YAML"]
    target_table = rows[0]["TARGET_TABLE"]
    
    if not quality_yaml:
        typer.secho(f"❌ No Quality YAML configured for dataset {dataset_id}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

    # In the real Runner, we need to pass the target table. 
    # Current GXRunner signature does not take table args natively in `run_quality_check`
    # We should update Run object context or refactor GXRunner, but for now we'll imply it via suite
    # Or better, we pass resolving logic.
    # Refactoring GXRunner to look at dataset object would be best, but fitting in current CLI structure:
    
    run_record = Run(
        dataset_id=dataset_id, # type: ignore
        run_type="quality",
        trigger_source="cli",
        status="running"
    )
    
    # HACK: Passing table info via custom hack or expectation injection is messy.
    # Correct Way: The Runner should parse the YAML *OR* we should inject the BatchRequest with correct table.
    # `run_quality_check` in previous step hardcoded "DEMO_TABLE".
    # I need to fix GXRunner to accept `target_table` or pass it in `run.dataset_context`.
    
    # Extending GXRunner.run_quality_check to accept target_table optional arg?
    # Or updating Run object? Let's assume we modify GXRunner to accept it.
    
    result_run = runner.run_quality_check(run_record, quality_yaml, target_table=target_table, output_dir=output_dir)
    
    if result_run.status == "passed":
        typer.secho("Quality Check Passed ✅", fg=typer.colors.GREEN)
    else:
        typer.secho(f"Quality Check Failed ❌: {result_run.result_json}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

@app.command()
def run_drift(
    dataset_id: str = typer.Option(..., help="UUID of the dataset"),
    days_back: int = typer.Option(1, help="Time Travel days lookback"),
    output_dir: str = typer.Option("./.report", help="Directory to save local report")
):
    """Run Evidently Drift Detection."""
    logger.info("CLI: Starting Drift Check", dataset_id=dataset_id)
    
    adapter = get_snowflake_adapter()
    runner = EvidentlyRunner(adapter)
    
    db = get_snowflake_adapter()
    schema_name = "CORE"
    query = f"SELECT drift_yaml, target_table FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
    rows = adapter.execute(query)
    
    if not rows:
        typer.secho(f"❌ Dataset {dataset_id} not found", fg=typer.colors.RED)
        raise typer.Exit(code=1)
        
    drift_yaml = rows[0]["DRIFT_YAML"]
    target_table = rows[0]["TARGET_TABLE"]

    if not drift_yaml:
        typer.secho("❌ No Drift YAML configured", fg=typer.colors.RED)
        raise typer.Exit(code=1)
    
    run_record = Run(
        dataset_id=dataset_id, # type: ignore
        run_type="drift",
        trigger_source="cli",
        status="running"
    )
    
    # Passing target_table to runner (Run_drift_check needs update too)
    result_run = runner.run_drift_check(run_record, drift_yaml, target_table=target_table, output_dir=output_dir)
    
    if result_run.status == "passed":
        typer.secho("Drift Check Passed ✅", fg=typer.colors.GREEN)
    else:
        typer.secho(f"Drift Check Failed ❌: {result_run.result_json}", fg=typer.colors.RED)
        raise typer.Exit(code=1)

@app.command()
def get_report(
    stage_path: str = typer.Argument(..., help="Path to report in stage (e.g. @LITMUS.CORE.REPORTS/drift/...)"),
    output_dir: str = typer.Option(".", help="Local directory to save the report")
):
    """Download a report from Snowflake Stage."""
    adapter = get_snowflake_adapter()
    
    # Ensure output dir exists
    os.makedirs(output_dir, exist_ok=True)
    
    # Normalize path (Ensure it starts with @)
    if not stage_path.startswith("@"):
        stage_path = f"@{stage_path}"
        
    typer.echo(f"Downloading {stage_path} to {output_dir}...")
    
    try:
        # GET command
        # Python Connector supports GET via execute, downloading to local machine
        query = f"GET {stage_path} file://{os.path.abspath(output_dir)}"
        adapter.execute(query)
        typer.secho(f"✅ Download complete.", fg=typer.colors.GREEN)
    except Exception as e:
        typer.secho(f"❌ Download failed: {e}", fg=typer.colors.RED)

if __name__ == "__main__":
    app()
