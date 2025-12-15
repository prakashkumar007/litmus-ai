#!/bin/bash
echo "Initializing LocalStack resources..."

# Create S3 Bucket for reports
awslocal s3 mb s3://litmus-reports

# Mock Bedrock (LocalStack Pro usually required for full Bedrock, checking availability)
# If using Community, we might need to mock responses differently (e.g. via mock server)
# For now, just setting up the bucket.
