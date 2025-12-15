import streamlit as st
import os
from typing import List, Dict
from dotenv import load_dotenv

# Load env vars from .env file
load_dotenv()

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.bedrock_adapter import BedrockAdapter
from litmus.agent.tools import SchemaInspector, ConfigGenerator
from litmus.engines.gx_runner import GXRunner
from litmus.engines.evidently_runner import EvidentlyRunner
from litmus.domain.models import Run
import uuid
import datetime

# Page Config
st.set_page_config(page_title="Litmus Agent", page_icon="🧪", layout="wide")



st.title("🧪 Litmus: Agentic DataOps")

# Session State Initialization
if "messages" not in st.session_state:
    st.session_state.messages = []
if "step" not in st.session_state:
    st.session_state.step = "init"  # init -> table_select -> review -> done

# Dependency Injection (Placeholder: In production, load from env)
# For now, we assume env vars are set or we use dummy config for UI testing
def get_tools():
    # Load config from env or secrets
    snow_config = {
        "account": os.getenv("SNOWFLAKE_ACCOUNT"),
        "user": os.getenv("SNOWFLAKE_USER"),
        "private_key": os.getenv("SNOWFLAKE_PRIVATE_KEY"),
        "password": os.getenv("SNOWFLAKE_PASSWORD"),
        "role": os.getenv("SNOWFLAKE_ROLE"),
        "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE"),
        "database": os.getenv("SNOWFLAKE_DATABASE"),
        "schema": os.getenv("SNOWFLAKE_SCHEMA"),
    }
    
    # Returning None to indicate "Not Connected" if env missing
    if not os.getenv("SNOWFLAKE_ACCOUNT"):
        return None, None, None
        
    snow = SnowflakeAdapter(snow_config)
    
    # LLM Selection Logic
    env = os.getenv("LITMUS_ENV", "development").lower()
    llm_provider = os.getenv("LITMUS_LLM_PROVIDER", "bedrock").lower()
    
    # Strict Production Rule: No Ollama in Production
    if env == "production" and llm_provider == "ollama":
        st.warning("⚠️ Configuration Override: 'ollama' is not allowed in production. Falling back to Bedrock.")
        llm_provider = "bedrock"
    
    if llm_provider == "ollama":
        from litmus.infra.ollama_adapter import OllamaAdapter
        llm = OllamaAdapter()
        st.sidebar.success(f"🤖 LLM: Ollama ({os.getenv('OLLAMA_MODEL', 'default')})")
    else:
        # Default to Bedrock
        from litmus.infra.bedrock_adapter import BedrockAdapter
        llm = BedrockAdapter()
        st.sidebar.success("☁️ LLM: AWS Bedrock")
    
    inspector = SchemaInspector(snow)
    generator = ConfigGenerator(llm)
    from litmus.agent.tools import ConfigPublisher
    publisher = ConfigPublisher(snow)
    return inspector, generator, publisher

inspector, generator, publisher = get_tools()

# Sidebar
with st.sidebar:
    st.header("Configuration")
    if not inspector:
        st.warning("⚠️ Snowflake Credentials Missing in Environment")
    else:
        st.success("✅ Connected to Snowflake")
    
    st.markdown("---")
    st.subheader("🛠️ Available Agent Tools")
    
    # Show which tools are loaded
    tools_status = []
    if inspector:
        tools_status.append("✅ SchemaInspector - Inspect table schemas")
        tools_status.append("✅ ConfigGenerator - Generate quality/drift configs")
        tools_status.append("✅ ConfigPublisher - Save configs to database")
        tools_status.append("✅ QualityCheckRunner - Execute GX quality checks")
        tools_status.append("✅ DriftCheckRunner - Execute Evidently drift checks")
    else:
        tools_status.append("❌ Tools unavailable (no Snowflake connection)")
    
    for tool in tools_status:
        st.caption(tool)
    
    st.markdown("---")
    if st.button("Reset Conversation"):
        st.session_state.messages = []
        st.session_state.step = "init"
        st.rerun()

# Helper Functions for UI Rendering
def render_help():
    st.markdown("## 🧪 Litmus Agent - Available Commands")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.info("### 📊 Dataset Management")
        st.markdown("""
        - **List datasets** - Show all configured datasets
        - **Run checks on [ID]** - Select a dataset for testing
        - **View config [ID]** - Show quality and drift YAML
        """)
        
    with col2:
        st.info("### 🛠️ Advanced Tools")
        st.markdown("""
        - **Use tool** - List all available tools
        - **Inspect Schema** - `Use tool SchemaInspector [TABLE]`
        - **Run Quality** - `Use tool QualityCheckRunner [ID]`
        - **Run Drift** - `Use tool DriftCheckRunner [ID]`
        """)

    st.markdown("### 🔍 Analyze New Table")
    tab1, tab2 = st.tabs(["Existing Table", "From DDL"])
    
    with tab1:
        st.code("Analyze table CUSTOMERS", language="text")
        
    with tab2:
        st.markdown("Just paste your `CREATE TABLE` statement directly:")
        st.code("""CREATE TABLE CUSTOMERS (
    customer_id INT NOT NULL,
    email VARCHAR(255),
    status VARCHAR(50),
    created_at TIMESTAMP
)""", language="sql")
        st.caption("💡 Tip: No need to create the table first!")

def render_dataset_list(rows):
    import pandas as pd
    data = []
    for row in rows:
        data.append({
            "Dataset ID": row['DATASET_ID'],
            "Target Table": row['TARGET_TABLE'],
            "Created At": row['CREATED_AT']
        })
    
    df = pd.DataFrame(data)
    
    st.markdown("## 📊 Configured Datasets")
    st.dataframe(
        df,
        column_config={
            "Dataset ID": st.column_config.TextColumn("ID", help="Unique Identifier"),
            "Target Table": st.column_config.TextColumn("Table", help="Target Snowflake Table"),
            "Created At": st.column_config.DatetimeColumn("Created Time", format="D MMM YYYY, h:mm a")
        },
        use_container_width=True,
        hide_index=True
    )
    st.info("💡 To run checks, type: **'Run checks on [Dataset ID]'**")

def render_config_review(table, quality_yaml, drift_yaml, source):
    st.success(f"✅ Configuration Generated for **{table}** ({source})")
    
    with st.expander("📋 Quality Rules (Great Expectations)", expanded=True):
        st.code(quality_yaml, language="yaml")
        
    with st.expander("📉 Drift Monitors (Evidently)", expanded=False):
        st.code(drift_yaml, language="yaml")
        
    st.markdown("---")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown("**Next Steps:**")
    with col2:
        st.markdown("- Type **'Yes'** to save")
    with col3:
        st.markdown("- Type **'Modify'** to change")

# Chat Interface
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# Agent Logic
if prompt := st.chat_input("What would you like to do?"):
    # Add user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Simplified Agent Loop
    with st.chat_message("assistant"):
        response_text = "" # For history
        
        if inspector is None:
            st.error("I cannot connect to Snowflake. Please check your environment variables.")
            response_text = "Connection Error"
        
        elif "list datasets" in prompt.lower() or "show datasets" in prompt.lower():
            # List all configured datasets
            try:
                schema_name = "CORE"

                query = f"SELECT dataset_id, target_table, created_at FROM {schema_name}.LITMUS_DATASETS ORDER BY created_at DESC LIMIT 10"
                rows = inspector.db.execute(query)
                
                if not rows:
                    render_help()
                    response_text = "Displayed Help"
                else:
                    render_dataset_list(rows)
                    response_text = "Displayed Dataset List"
            except Exception as e:
                st.error(f"Failed to list datasets: {e}")
                response_text = f"Error: {e}"
        
        elif "run checks on" in prompt.lower():
            # Extract dataset ID from prompt
            parts = prompt.lower().split("run checks on")
            if len(parts) > 1:
                dataset_id = parts[1].strip()
                
                try:
                    # Fetch dataset info
                    schema_name = "CORE"

                    query = f"SELECT target_table FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
                    rows = inspector.db.execute(query)
                    
                    if not rows:
                        st.error(f"Dataset `{dataset_id}` not found.")
                        response_text = "Dataset not found"
                    else:
                        target_table = rows[0]['TARGET_TABLE']
                        st.session_state.last_dataset_id = dataset_id
                        st.session_state.last_target_table = target_table
                        
                        st.success(f"✅ Dataset found: **{target_table}**")
                        st.markdown("Type **'Run Checks'** to execute Quality and Drift tests.")
                        response_text = f"Selected dataset {target_table}"
                except Exception as e:
                    st.error(f"Failed to fetch dataset: {e}")
                    response_text = f"Error: {e}"
            else:
                st.warning("Please specify a dataset ID. Example: **'Run checks on [DATASET_ID]'**")
                response_text = "Missing Dataset ID"
        
        elif "view config" in prompt.lower() or "show config" in prompt.lower():
            # View quality and drift YAML for a dataset
            parts = prompt.lower().replace("view config", "").replace("show config", "").strip().split()
            if len(parts) > 0:
                dataset_id = parts[0]
                
                try:
                    schema_name = "CORE"

                    query = f"SELECT target_table, quality_yaml, drift_yaml FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
                    rows = inspector.db.execute(query)
                    
                    if not rows:
                        st.error(f"Dataset `{dataset_id}` not found.")
                        response_text = "Dataset not found"
                    else:
                        table = rows[0]['TARGET_TABLE']
                        quality_yaml = rows[0]['QUALITY_YAML']
                        drift_yaml = rows[0]['DRIFT_YAML']
                        
                        st.markdown(f"## Configuration for **{table}**")
                        with st.expander("📋 Quality Rules", expanded=True):
                            st.code(quality_yaml, language="yaml")
                        with st.expander("📉 Drift Monitors", expanded=True):
                            st.code(drift_yaml, language="yaml")
                        
                        st.info(f"Type **'Run checks on {dataset_id}'** to execute these tests.")
                        response_text = f"Displayed config for {table}"
                except Exception as e:
                    st.error(f"Failed to fetch configuration: {e}")
                    response_text = f"Error: {e}"
            else:
                st.warning("Please specify a dataset ID. Example: **'View config [DATASET_ID]'**")
                response_text = "Missing Dataset ID"
        
        elif "use tool" in prompt.lower():
            # Allow explicit tool invocation
            parts = prompt.lower().split("use tool")
            if len(parts) > 1:
                tool_request = parts[1].strip()
                
                # Parse tool name and arguments
                if "schemainspector" in tool_request or "inspect" in tool_request:
                    # Extract table name
                    table_match = tool_request.split()
                    if len(table_match) > 1:
                        table_name = table_match[-1]
                        try:
                            schema_info = inspector.get_table_schema(table_name)
                            if "error" in schema_info:
                                st.error(f"❌ {schema_info['error']}")
                                response_text = "Schema Error"
                            else:
                                st.markdown(f"## 🔍 SchemaInspector Results")
                                st.json(schema_info)
                                response_text = "Displayed Schema"
                        except Exception as e:
                            st.error(f"SchemaInspector failed: {e}")
                            response_text = f"Error: {e}"
                    else:
                        st.warning("Please specify a table name. Example: **'Use tool SchemaInspector CUSTOMERS'**")
                        response_text = "Missing Table Name"
                
                elif "qualitycheckrunner" in tool_request or "quality check" in tool_request:
                    # Extract dataset ID
                    parts = tool_request.split()
                    if len(parts) > 1:
                        dataset_id = parts[-1]
                        try:
                            from litmus.agent.tools import QualityCheckRunner
                            quality_tool = QualityCheckRunner(inspector.db)
                            result = quality_tool.run_check(dataset_id)
                            
                            if "error" in result:
                                st.error(f"Quality check failed: {result['error']}")
                                response_text = "Quality Check Failed"
                            else:
                                st.success("✅ Quality Check Completed")
                                st.json(result)
                                response_text = "Quality Check Completed"
                        except Exception as e:
                            st.error(f"QualityCheckRunner failed: {e}")
                            response_text = f"Error: {e}"
                    else:
                        st.warning("Please specify a dataset ID.")
                        response_text = "Missing Dataset ID"
                
                elif "driftcheckrunner" in tool_request or "drift check" in tool_request:
                    # Extract dataset ID
                    parts = tool_request.split()
                    if len(parts) > 1:
                        dataset_id = parts[-1]
                        try:
                            from litmus.agent.tools import DriftCheckRunner
                            drift_tool = DriftCheckRunner(inspector.db)
                            result = drift_tool.run_check(dataset_id)
                            
                            if "error" in result:
                                st.error(f"Drift check failed: {result['error']}")
                                response_text = "Drift Check Failed"
                            else:
                                st.success("✅ Drift Check Completed")
                                st.json(result)
                                response_text = "Drift Check Completed"
                        except Exception as e:
                            st.error(f"DriftCheckRunner failed: {e}")
                            response_text = f"Error: {e}"
                    else:
                        st.warning("Please specify a dataset ID.")
                        response_text = "Missing Dataset ID"
                
            else:
                st.warning("Please specify which tool to use.")
                response_text = "Missing Tool Name"
        

        elif "create table" in prompt.lower() or "analyze" in prompt.lower():
            # Support both:
            # 1. Analyze table [TABLE_NAME] - for existing Snowflake tables
            # 2. Analyze table [DDL] - for DDL statements
            
            # Check if it's a DDL statement
            is_ddl = "create table" in prompt.lower()            
            if is_ddl:
                # Extract DDL from prompt
                ddl = prompt.strip()
                
                try:
                    # Parse DDL to get table name
                    import re
                    table_match = re.search(r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([^\s(]+)', ddl, re.IGNORECASE)
                    if table_match:
                        table_name = table_match.group(1).strip().split('.')[-1]  # Get just table name
                    else:
                        table_name = "UNKNOWN_TABLE"
                    
                    st.info(f"📝 Analyzing DDL for table: **{table_name}**")
                    
                    # Generate configs from DDL
                    quality_yaml = generator.generate_quality_config(ddl=ddl)
                    drift_yaml = generator.generate_drift_config(ddl=ddl)
                    
                    # Store iLITMUSAIn session state for review
                    st.session_state.pending_config = {
                        'table': table_name,
                        'quality': quality_yaml,
                        'drift': drift_yaml,
                        'source': 'ddl'
                    }
                    
                    render_config_review(table_name, quality_yaml, drift_yaml, "DDL")
                    response_text = "Configs Generated from DDL"

                except Exception as e:
                    st.error(f"Failed to parse DDL: {e}")
                    response_text = f"Error: {e}"
            
            else:
                # Existing table analysis
                parts = prompt.split()
                if len(parts) >= 2:
                    table_name = parts[-1].strip()
                    
                    try:
                        st.info(f"🔍 Inspecting table: **{table_name}**")
                        schema_info = inspector.get_table_schema(table_name)
                        
                        if "error" in schema_info:
                            st.error(f"{schema_info['error']}")
                            response_text = "Schema Error"
                        else:
                            # Generate Configs
                            quality_yaml = generator.generate_quality_config(schema_info=schema_info)
                            drift_yaml = generator.generate_drift_config(schema_info=schema_info)
                            
                            # Store in session state for review
                            st.session_state.pending_config = {
                                'table': table_name,
                                'quality': quality_yaml,
                                'drift': drift_yaml,
                                'source': 'snowflake'
                            }
                            
                            render_config_review(table_name, quality_yaml, drift_yaml, "Snowflake")
                            response_text = "Configs Generated from Table"

                    except Exception as e:
                        st.error(f"Failed to analyze table: {e}")
                        response_text = f"Error: {e}"
                else:
                     render_help()
                     response_text = "Help Displayed"

        elif prompt.lower() == "approve" and "pending_config" in st.session_state:
            # Save to snowflake
            cfg = st.session_state.pending_config
            
            try:
                # Default Project ID for MVP
                project_id = "default_project" 
                
                dataset_id = publisher.publish(
                    project_id=project_id,
                    target_table=cfg['table'],
                    quality_yaml=cfg['quality'],
                    drift_yaml=cfg['drift']
                )
                schema_name = "CORE"

                st.success(f"✅ Configuration saved! ID: `{dataset_id}`")
                
                # Cleanup and Store Context
                del st.session_state.pending_config
                st.session_state.last_dataset_id = dataset_id
                st.session_state.last_target_table = cfg['table']
                
                response_text = f"Published dataset {dataset_id}"
                
            except Exception as e:
                st.error(f"Failed to save configuration: {e}")
                response_text = f"Error: {e}"
            
        elif ("run checks" in prompt.lower() or "execute" in prompt.lower()) and "last_dataset_id" in st.session_state:
            # Execute Runners
            dataset_id = st.session_state.last_dataset_id
            target_table = st.session_state.last_target_table
            
            st.info(f"🚀 Starting execution for Dataset `{dataset_id}`...")
            
            # --- QUALITY CHECK ---
            with st.status("Running Quality Checks (Great Expectations)...", expanded=True) as status:
                try:
                    # Fetch Config (We could store it, but fetching proves DB roundtrip)
                    # For MVP speed, let's just fetch from DB to be clean
                    schema_name = "CORE"

                    q_query = f"SELECT quality_yaml, drift_yaml FROM {schema_name}.LITMUS_DATASETS WHERE dataset_id = '{dataset_id}'"
                    rows = inspector.db.execute(q_query) 
                    if not rows:
                        st.error("Dataset not found!")
                        raise ValueError("Dataset missing")
                        
                    quality_yaml = rows[0]["QUALITY_YAML"]
                    drift_yaml = rows[0]["DRIFT_YAML"]
                    
                    # Run GX
                    import tempfile
                    import os
                    from streamlit.components.v1 import html as st_html

                    # Create a persistent directory for this run's reports
                    # Saving to .report as requested
                    ui_report_dir = os.path.abspath(".report")
                    os.makedirs(ui_report_dir, exist_ok=True)
                    
                    gx_run = Run(dataset_id=dataset_id, run_type="quality", trigger_source="chat", status="running")
                    gx_runner = GXRunner(inspector.db)
                    # Pass local output dir
                    gx_result = gx_runner.run_quality_check(gx_run, quality_yaml, target_table=target_table, output_dir=ui_report_dir)
                    
                    if gx_result.status == "passed":
                        st.write("✅ Quality Checks Passed")
                    else:
                        st.write(f"❌ Quality Checks Failed: {gx_result.result_json}")
                    
                    # Display Quality Report (HTML Data Docs)
                    st.write("📊 Quality Report")
                    q_report_path = os.path.join(ui_report_dir, f"quality_report_{gx_run.run_id}.html")
                    
                    if os.path.exists(q_report_path):
                        with open(q_report_path, "r", encoding="utf-8") as f:
                            q_html_content = f.read()
                            st_html(q_html_content, height=800, scrolling=True)
                    else:
                        st.error(f"Quality report not found at {q_report_path}")

                        
                    # Run Drift
                    st.write("Running Drift Checks (Evidently)...")
                    ev_run = Run(dataset_id=dataset_id, run_type="drift", trigger_source="chat", status="running")
                    ev_runner = EvidentlyRunner(inspector.db)
                    
                    ev_result = ev_runner.run_drift_check(ev_run, drift_yaml, target_table=target_table, output_dir=ui_report_dir)
                    
                    if ev_result.status == "passed":
                        st.write("✅ Drift Checks Passed")
                    else:
                        st.write(f"❌ Drift Checks Failed: {ev_result.result_json}")
                        
                    # Display Drift Report (HTML)
                    st.write("📉 Drift Report")
                    d_report_path = os.path.join(ui_report_dir, f"drift_report_{ev_run.run_id}.html")
                    if os.path.exists(d_report_path):
                        with open(d_report_path, "r", encoding="utf-8") as f:
                            html_content = f.read()
                            # Render HTML (Height needs to be enough)
                            st_html(html_content, height=800, scrolling=True)
                    else:
                        st.warning("Drift Report file not found locally.")
                        
                    status.update(label="Execution Complete!", state="complete", expanded=False)
                    response_text = "Execution Complete"
                    
                except Exception as e:
                    st.error(f"Execution failed: {e}")
                    status.update(state="error")
                    response_text = f"Error: {e}"

        else:
             render_help()
             response_text = "Help Displayed"

        st.session_state.messages.append({"role": "assistant", "content": response_text})

