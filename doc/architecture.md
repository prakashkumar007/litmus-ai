# Litmus System Architecture

The following diagram illustrates the high-level architecture of the Litmus Agentic DataOps framework.

```mermaid
graph TD
    %% Styling
    classDef ui fill:#e1f5fe,stroke:#01579b,stroke-width:2px,color:#000
    classDef agent fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px,color:#000
    classDef engine fill:#fff3e0,stroke:#ef6c00,stroke-width:2px,color:#000
    classDef infra fill:#f3e5f5,stroke:#7b1fa2,stroke-width:2px,color:#000
    classDef db fill:#f3e5f5,stroke:#7b1fa2,stroke-width:2px,shape:cylinder,color:#000

    %% User Layer
    subgraph UI ["User Interface"]
        Streamlit["Streamlit App"]:::ui
        CLI["CLI Tool"]:::ui
    end

    %% Agent Layer
    subgraph AgentLayer ["Agent Layer"]
        Agent["Litmus Agent"]:::agent
        
        subgraph Tools ["Agent Tools"]
            SchemaInsp["Schema Inspector"]:::agent
            ConfigGen["Config Generator"]:::agent
            ConfigPub["Config Publisher"]:::agent
            QualityRun["Quality Check Runner"]:::agent
            DriftRun["Drift Check Runner"]:::agent
        end
    end

    %% Engine Layer
    subgraph Engines ["Execution Engines"]
        GX["Great Expectations Runner"]:::engine
        Evidently["Evidently AI Runner"]:::engine
    end

    %% Infrastructure Layer
    subgraph Infra ["Infrastructure & Services"]
        LLM["LLM Service<br/>(Bedrock / Ollama)"]:::infra
        SnowflakeDB[("Snowflake Data Cloud<br/>(Target Data & Configs)")]:::db
        LocalFS[("Local File System<br/>(Reports)")]:::db
    end

    %% Relationships
    Streamlit -->|Interacts with| Agent
    CLI -->|Interacts with| Agent

    Agent -->|Uses| Tools

    %% Tool Interactions
    SchemaInsp -->|Reads Schema| SnowflakeDB
    ConfigGen -->|Prompts for Config| LLM
    ConfigGen -->|Returns YAML| Agent
    
    ConfigPub -->|Persists Configs| SnowflakeDB

    QualityRun -->|Triggers| GX
    DriftRun -->|Triggers| Evidently

    %% Engine Interactions
    GX -->|Validates Data| SnowflakeDB
    GX -->|Writes Artifacts| LocalFS
    
    Evidently -->|Detects Drift| SnowflakeDB
    Evidently -->|Writes Artifacts| LocalFS
```

## Component Description

### User Interface
- **Streamlit App**: The primary web interface for interacting with the Litmus agent, visualizing schemas, and running checks.
- **CLI**: A command-line alternative for scripting and automation.

### Agent Layer
- **Litmus Agent**: The core reasoner that orchestrates tasks based on user input.
- **Tools**:
    - **Schema Inspector**: Fetches table metadata (columns, types) from Snowflake to understand the data structure.
    - **Config Generator**: Uses LLMs (Bedrock/Ollama) to intelligently generate GX and Evidently configurations from table schemas.
    - **Config Publisher**: Stores generated configurations in the `LITMUS_DATASETS` table in Snowflake for reproducibility.
    - **Runners**: Wrappers for GX and Evidently that handle execution logic.

### Execution Engines
- **Great Expectations (GX)**: Executes data quality assertions (null checks, range checks, uniqueness) against Snowflake tables.
- **Evidently AI**: Performs statistical tests to detect data drift (distribution changes) between reference and current data.

### Infrastructure
- **Snowflake**: detailed data warehouse acting as both the target for quality/drift checks and the storage for Litmus metadata.
- **LLM Services**: Provides the intelligence for generating domain-specific configurations (via Bedrock or Ollama).
