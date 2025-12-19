import pytest
import os
from unittest.mock import MagicMock, patch
import pandas as pd

# Mock Environment Variables
@pytest.fixture(autouse=True)
def mock_env():
    with patch.dict(os.environ, {
        "SNOWFLAKE_ACCOUNT": "dummy_account",
        "SNOWFLAKE_USER": "dummy_user",
        "SNOWFLAKE_PASSWORD": "dummy_password",
        "AWS_ACCESS_KEY_ID": "dummy_key", 
        "AWS_SECRET_ACCESS_KEY": "dummy_secret"
    }):
        yield

# Mock Snowflake Adapter
@pytest.fixture
def mock_snowflake_adapter():
    adapter = MagicMock()
    # Default behavior: return some dummy data
    adapter.execute.return_value = [{"col1": 1, "col2": "a"}]
    # Mock config property
    adapter.config = {
        "user": "dummy", "account": "dummy", "role": "sysadmin", 
        "warehouse": "wh", "database": "db", "schema": "public",
        "password": "pass"
    }
    return adapter

# Mock S3 Adapter
@pytest.fixture
def mock_s3_adapter():
    s3 = MagicMock()
    s3.upload_file.return_value = "s3://bucket/report.html"
    return s3

# Mock Config Generator
@pytest.fixture
def mock_llm_generator():
    gen = MagicMock()
    gen.generate_quality_config.return_value = "expectations: []"
    gen.generate_drift_config.return_value = "time_travel_days: 1"
    return gen
