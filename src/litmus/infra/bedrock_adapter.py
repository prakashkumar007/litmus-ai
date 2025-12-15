import json
import boto3
import os
from typing import Dict, Any, Optional
from structlog import get_logger

logger = get_logger()

class BedrockAdapter:
    """
    Adapter for AWS Bedrock Runtime.
    Supports switching between standard AWS and LocalStack (if configured).
    """

    def __init__(self, region_name: str = "us-east-1", endpoint_url: Optional[str] = None):
        """
        Initialize Bedrock client.
        
        Args:
            region_name: AWS region (default: us-east-1)
            endpoint_url: Optional override. Defaults to env var AWS_ENDPOINT_URL.
        """
        # Prioritize Environment Variable for LocalStack
        self.endpoint_url = endpoint_url or os.getenv("AWS_ENDPOINT_URL")
        
        # If explicitly requested 'localstack' or implied by env
        if not self.endpoint_url and os.getenv("LITMUS_ENV") != "production":
             # Default fallback for development safety if users forget to set it
             # self.endpoint_url = "http://localhost:4566"
             pass
             
        logger.info("Initializing Bedrock Client", region=region_name, endpoint=self.endpoint_url)

        self.client = boto3.client(
            service_name="bedrock-runtime",
            region_name=region_name,
            endpoint_url=self.endpoint_url
        )

    def invoke_model(self, prompt: str, model_id: str = "anthropic.claude-3-sonnet-20240229-v1:0") -> str:
        """
        Invoke a Bedrock model with a prompt.
        Currently optimized for Claude 3 format.
        """
        logger.info("Invoking Bedrock model", model_id=model_id)

        # Format payload for Claude 3
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 4096,
            "messages": [
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        })

        try:
            response = self.client.invoke_model(
                body=body,
                modelId=model_id,
                accept="application/json",
                contentType="application/json"
            )

            response_body = json.loads(response.get("body").read())
            logger.debug("Bedrock response received")
            
            # Extract content from Claude 3 response structure
            content = response_body.get("content", [])
            if content and isinstance(content, list):
                return content[0].get("text", "")
            return ""

        except Exception as e:
            logger.error("Bedrock invocation failed", error=str(e))
            raise RuntimeError(f"LLM generation failed: {e}")
