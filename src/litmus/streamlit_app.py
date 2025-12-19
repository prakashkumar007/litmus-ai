import streamlit as st
import os
import yaml
import glob
from pathlib import Path
from dotenv import load_dotenv
import uuid
import pandas as pd
from datetime import datetime

# Load env vars
load_dotenv()

from litmus.infra.snowflake_adapter import SnowflakeAdapter
from litmus.infra.config import load_config
from litmus.agent.tools import SchemaInspector, ConfigGenerator
from litmus.engines.gx_runner import GXRunner
from litmus.engines.evidently_runner import EvidentlyRunner
from litmus.domain.models import Run

# --- CONFIG & SETUP ---
st.set_page_config(page_title="Litmus Agent", page_icon="🧪", layout="wide")
st.title("🧪 Litmus: Agentic DataOps (Stateless Mode)")

@st.cache_resource
def get_global_config():
    try:
        return load_config("litmus.yml")
    except:
        return {}

LITMUS_CONFIG = get_global_config()

def get_tools():
    # Load Snowflake Config
    snow_config = LITMUS_CONFIG.get("snowflake", {})
    if not snow_config.get("account"):
        # Fallback to env for UI dev if litmus.yml missing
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
    
    if not snow_config.get("account"):
        return None, None
        
    snow = SnowflakeAdapter(snow_config)
    
    # LLM Setup
    agent_config = LITMUS_CONFIG.get("agent", {})
    provider = agent_config.get("provider", "bedrock").lower()
    
    if provider == "ollama":
        from litmus.infra.ollama_adapter import OllamaAdapter
        llm = OllamaAdapter()
        st.sidebar.success("🤖 LLM: Ollama")
    else:
        from litmus.infra.bedrock_adapter import BedrockAdapter
        llm = BedrockAdapter()
        st.sidebar.success("☁️ LLM: AWS Bedrock")
    
    inspector = SchemaInspector(snow)
    generator = ConfigGenerator(llm)
    return inspector, generator

inspector, generator = get_tools()

# --- SIDEBAR ---
with st.sidebar:
    st.header("Status")
    if inspector:
        st.success("✅ Connected to Snowflake")
    else:
        st.error("❌ No Connection")
        st.info("Check `litmus.yml` or Environment Variables")

    st.markdown("---")
    st.subheader("📂 Local Projects (.litmus/)")
    
    # Scan .litmus directory
    root_dir = Path(".litmus")
    if root_dir.exists():
        tables = [d.name for d in root_dir.iterdir() if d.is_dir()]
        st.write(f"Found {len(tables)} tables")
        for t in tables:
            st.code(t, language="text")
    else:
        st.warning(".litmus/ directory not found")

    st.markdown("---")
    if st.button("Clear History"):
        st.session_state.messages = []
        st.session_state.step = "init"
        st.rerun()

# --- HELPER FUNCTIONS ---
def scan_datasets():
    """Scan local file system for configured tables."""
    root = Path(".litmus")
    if not root.exists():
        return []
    
    datasets = []
    for d in root.iterdir():
        if d.is_dir():
            q_path = d / "quality.yaml"
            d_path = d / "drift.yaml"
            if q_path.exists() or d_path.exists():
                stat = d.stat()
                created = datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M")
                datasets.append({
                    "Table": d.name,
                    "Quality": "✅" if q_path.exists() else "❌",
                    "Drift": "✅" if d_path.exists() else "❌",
                    "Created": created
                })
    return datasets

# --- CHAT INTERFACE ---
if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if prompt := st.chat_input("Command (e.g., 'Analyze ORDERS' or 'Run checks on ORDERS')"):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        response_text = ""
        
        if not inspector:
            st.error("System not initialized. Please configure credentials.")
        
        elif "list datasets" in prompt.lower() or "show datasets" in prompt.lower():
            ds = scan_datasets()
            if ds:
                st.markdown("### 📂 Configured Datasets")
                st.dataframe(pd.DataFrame(ds), hide_index=True)
                response_text = "Listed datasets."
            else:
                st.info("No datasets found in `.litmus/`.")
                response_text = "No datasets found."

        elif "analyze" in prompt.lower():
            # Analyze Table Logic
            try:
                table_name = prompt.split()[-1].strip().upper()
                st.info(f"🔍 Inspecting **{table_name}**...")
                
                schema = inspector.get_table_schema(table_name)
                if "error" in schema:
                    st.error(f"Failed to inspect: {schema['error']}")
                    response_text = f"Error: {schema['error']}"
                else:
                    quality_yaml = generator.generate_quality_config(schema_info=schema)
                    drift_yaml = generator.generate_drift_config(schema_info=schema)
                    
                    st.session_state.pending_config = {
                        "table": table_name,
                        "quality": quality_yaml,
                        "drift": drift_yaml
                    }
                    
                    st.success(f"Generated Configs for {table_name}")
                    with st.expander("Review Quality Config"):
                        st.code(quality_yaml, language="yaml")
                    with st.expander("Review Drift Config"):
                        st.code(drift_yaml, language="yaml")
                    
                    st.info("Type **'Save'** to write these to disk.")
                    response_text = f"Analyzed {table_name}"
            except Exception as e:
                st.error(f"Analysis failed: {e}")
                response_text = str(e)

        elif "save" in prompt.lower() and "pending_config" in st.session_state:
            cfg = st.session_state.pending_config
            table = cfg["table"]
            target_dir = os.path.join(".litmus", table)
            os.makedirs(target_dir, exist_ok=True)
            
            with open(os.path.join(target_dir, "quality.yaml"), "w") as f:
                f.write(cfg["quality"])
            with open(os.path.join(target_dir, "drift.yaml"), "w") as f:
                f.write(cfg["drift"])
                
            st.success(f"✅ Saved configurations to `{target_dir}`")
            del st.session_state.pending_config
            response_text = f"Saved config for {table}"

        elif "run checks on" in prompt.lower():
            try:
                table_name = prompt.lower().split("run checks on")[-1].strip().upper()
                target_dir = os.path.join(".litmus", table_name)
                
                if not os.path.exists(target_dir):
                    st.error(f"No configuration found for {table_name} in `.litmus/`")
                    response_text = "Config not found"
                else:
                    st.info(f"🚀 Running checks for **{table_name}**...")
                    report_bucket = LITMUS_CONFIG.get("storage", {}).get("bucket")
                    
                    # LOAD CONFIGS
                    q_path = os.path.join(target_dir, "quality.yaml")
                    d_path = os.path.join(target_dir, "drift.yaml")
                    
                    report_dir = f".report/{table_name}"
                    
                    # RUN QUALITY
                    if os.path.exists(q_path):
                        with open(q_path) as f: q_yaml = f.read()
                        
                        run = Run(run_id=uuid.uuid4(), dataset_id=uuid.uuid4(), project_id=uuid.uuid4(), 
                                  target_table=table_name, target_database="", target_schema="", 
                                  run_type="quality", trigger_source="chat", status="running")
                        
                        gx = GXRunner(inspector.db)
                        res = gx.run_quality_check(run, q_yaml, table_name, output_dir=f"{report_dir}/quality", s3_bucket=report_bucket)
                        
                        if res.status == "passed":
                            st.success("✅ Quality Check Passed")
                        else:
                            st.error("❌ Quality Check Failed")

                        # Display Report
                        st.markdown(f"[View Report]({res.report_stage_path})")

                    # RUN DRIFT
                    if os.path.exists(d_path):
                        with open(d_path) as f: d_yaml = f.read()

                        run = Run(run_id=uuid.uuid4(), dataset_id=uuid.uuid4(), project_id=uuid.uuid4(), 
                                  target_table=table_name, target_database="", target_schema="", 
                                  run_type="drift", trigger_source="chat", status="running")
                                  
                        ev = EvidentlyRunner(inspector.db)
                        res = ev.run_drift_check(run, d_yaml, table_name, output_dir=f"{report_dir}/drift", s3_bucket=report_bucket)
                        
                        if res.status == "passed":
                            st.success("✅ Drift Check Passed")
                        else:
                            st.error("❌ Drift Check Failed")
                            
                        st.markdown(f"[View Report]({res.report_stage_path})")

                    response_text = f"Executed checks for {table_name}"
            except Exception as e:
                st.error(f"Execution Error: {e}")
                response_text = str(e)
                
        else:
            st.info("ℹ️ Commands: 'List Datasets', 'Analyze [TABLE]', 'Run checks on [TABLE]'")
            response_text = "Help displayed"
            
        st.session_state.messages.append({"role": "assistant", "content": response_text})
