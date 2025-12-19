from datetime import datetime
from typing import Optional, Dict, Any
from uuid import UUID, uuid4
from pydantic import BaseModel, ConfigDict, Field

class LitmusModel(BaseModel):
    """Base model for all Litmus domain entities."""
    model_config = ConfigDict(from_attributes=True)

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
