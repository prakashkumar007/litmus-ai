import requests
import json
import os
from structlog import get_logger

logger = get_logger()

class OllamaAdapter:
    """
    Infrastructure adapter for interacting with local Ollama.
    """
    
    def __init__(self, model: str = "llama3"):
        """
        Initialize Ollama client.
        
        Args:
            model: Model name to use (default: llama3)
        """
        self.base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self.model = os.getenv("OLLAMA_MODEL", model)
        logger.info("Initializing Ollama Client", url=self.base_url, model=self.model)

    def invoke_model(self, prompt: str, model_id: str = None) -> str:
        """
        Invoke Ollama model with a prompt.
        """
        url = f"{self.base_url}/api/generate"
        
        # Use instance model unless override provided (and ignore bedrock specific IDs if passed)
        target_model = self.model
        
        payload = {
            "model": target_model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0.0
            }
        }
        
        try:
            logger.debug("Invoking Ollama", model=target_model)
            # Increased timeout for local inference
            response = requests.post(url, json=payload, timeout=300)
            response.raise_for_status()
            
            result = response.json()
            return result.get("response", "")
            
        except Exception as e:
            logger.error("Ollama generation failed", error=str(e))
            raise RuntimeError(f"Ollama generation failed: {e}")
