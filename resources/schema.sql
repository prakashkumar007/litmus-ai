-- LITMUS SCHEMA DDL
-- Execute this in your Snowflake Worksheet

CREATE SCHEMA IF NOT EXISTS CORE;
CREATE STAGE IF NOT EXISTS CORE.REPORTS;

-- 1. Projects (Tenants)
CREATE TABLE IF NOT EXISTS CORE.LITMUS_PROJECTS (
    project_id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    description VARCHAR,
    created_at TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

-- 2. Datasets (Stores Configs)
CREATE TABLE IF NOT EXISTS CORE.LITMUS_DATASETS (
    dataset_id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36),
    target_table VARCHAR(255) NOT NULL, -- Fully Qualified Name suggested
    quality_yaml VARCHAR,              -- Stores GX YAML
    drift_yaml VARCHAR,                -- Stores Evidently YAML
    created_at TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(),
    FOREIGN KEY (project_id) REFERENCES CORE.LITMUS_PROJECTS(project_id)
);

-- 3. Runs (Execution History)
CREATE TABLE IF NOT EXISTS CORE.LITMUS_RUNS (
    run_id VARCHAR(36) PRIMARY KEY,
    dataset_id VARCHAR(36),
    run_type VARCHAR(50),              -- 'quality' or 'drift'
    status VARCHAR(50),                -- 'running', 'passed', 'failed'
    result_json VARIANT,               -- Engine output stats
    execution_time_seconds FLOAT,
    report_url VARCHAR,                -- Path to report in Stage
    created_at TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(),
    FOREIGN KEY (dataset_id) REFERENCES CORE.LITMUS_DATASETS(dataset_id)
);

-- 4. Initial Seed Data (Optional Default Project)
INSERT INTO CORE.LITMUS_PROJECTS (project_id, name, description) 
SELECT 'default_project', 'Default Project', 'Auto-created project'
WHERE NOT EXISTS (SELECT 1 FROM CORE.LITMUS_PROJECTS WHERE project_id = 'default_project');
