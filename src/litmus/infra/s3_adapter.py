from typing import Optional
import boto3
import os
from structlog import get_logger

logger = get_logger()

class S3Adapter:
    """
    Adapter for interacting with AWS S3.
    """
    def __init__(self, bucket_name: str, region_name: Optional[str] = None):
        self.bucket_name = bucket_name
        # Boto3 implicitly grabs credentials from env vars:
        # AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION or AWS_DEFAULT_REGION
        self.s3_client = boto3.client("s3", region_name=region_name)

    def upload_file(self, local_path: str, key: str) -> str:
        """
        Uploads a file to S3.
        Returns the s3:// URL.
        """
        try:
            logger.info("Uploading to S3", bucket=self.bucket_name, key=key, path=local_path)
            self.s3_client.upload_file(local_path, self.bucket_name, key)
            return f"s3://{self.bucket_name}/{key}"
        except Exception as e:
            logger.error("Failed to upload to S3", error=str(e), bucket=self.bucket_name, key=key)
            # Re-raise or return empty? For pipelines, maybe re-raise to signal failure? 
            # Or log and continue (reports are secondary)?
            # Let's log and re-raise so the caller decides.
            raise e

    def upload_content(self, content: str, key: str, content_type: str = "text/html") -> str:
        """Upload string content directly to S3."""
        try:
            logger.info("Uploading content to S3", bucket=self.bucket_name, key=key, content_type=content_type)
            self.s3_client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=content,
                ContentType=content_type
            )
            return f"s3://{self.bucket_name}/{key}"
        except Exception as e:
            logger.error("Failed to upload content to S3", error=str(e), bucket=self.bucket_name, key=key)
            raise e
