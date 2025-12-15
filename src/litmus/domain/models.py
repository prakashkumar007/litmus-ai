from datetime import datetime
from typing import Optional, Dict, Any
from uuid import UUID, uuid4
from pydantic import BaseModel, ConfigDict, Field

class LitmusModel(BaseModel):
    """Base model for all Litmus domain entities."""
    model_config = ConfigDict(from_attributes=True)

class Project(LitmusModel):
    project_id: UUID = Field(default_factory=uuid4)
    name: str
    description: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    owner: Optional[str] = None

class Dataset(LitmusModel):
    dataset_id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    
    # Target Object
    target_database: str
    target_schema: str
    target_table: str
    
    # Configuration
    quality_yaml: Optional[str] = None
    drift_yaml: Optional[str] = None
    
    # Settings
    schedule_cron: Optional[str] = None
    is_active: bool = True
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class Run(LitmusModel):
    run_id: UUID = Field(default_factory=uuid4)
    dataset_id: UUID
    
    run_type: str  # 'quality' or 'drift'
    trigger_source: str  # 'cli', 'agent', 'task'
    status: str  # 'running', 'passed', 'failed', 'error'
    
    # Metrics
    execution_time_seconds: Optional[float] = None
    rows_processed: Optional[int] = None
    
    # Results
    result_json: Optional[Dict[str, Any]] = None
    report_stage_path: Optional[str] = None
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
