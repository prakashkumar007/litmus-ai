import os
import yaml
import re
from typing import Any, Dict
from structlog import get_logger

logger = get_logger()

# Regex to find ${VAR_NAME} or ${VAR_NAME:default}
ENV_VAR_PATTERN = re.compile(r'\$\{([^}^{]+)\}')

def _env_constructor(loader, node):
    """
    Custom YAML constructor to substitute ${ENV_VAR} with os.environ values.
    """
    value = loader.construct_scalar(node)
    match = ENV_VAR_PATTERN.match(value)
    if match:
        env_var = match.group(1)
        default = None
        if ":" in env_var:
            env_var, default = env_var.split(":", 1)
        return os.environ.get(env_var, default)
    return value

# Register the constructor (implicit or explicit tag? Let's just do post-processing or strict regex match)
# Actually, the standard pattern for python yaml with env vars usually involves adding a custom implicit resolver 
# or just walking the dict after load. 
# A cleaner way without custom yaml tags is: load as string, replace, then parse? 
# OR just post-process the dict.
# Let's use the post-processing approach for simplicity and safety (standard yaml loader).

def _expand_env_vars(data: Any) -> Any:
    """
    Recursively expand ${ENV_VAR} in string values of a dictionary/list.
    """
    if isinstance(data, dict):
        return {k: _expand_env_vars(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [_expand_env_vars(v) for v in data]
    elif isinstance(data, str):
        match = ENV_VAR_PATTERN.search(data)
        if match:
            # Note: This simple substitution handles "${VAR}". 
            # If you have "prefix-${VAR}-suffix", it needs re.sub.
            def replace(m):
                content = m.group(1)
                default = ""
                if ":" in content:
                    var_name, default = content.split(":", 1)
                else:
                    var_name = content
                
                # Warning: If var missing and no default, returns empty string or None?
                # User config usually expects a string.
                val = os.environ.get(var_name)
                if val is None:
                    if default:
                        return default
                    else:
                        # Log warning?
                        logger.warning(f"Environment variable {var_name} not found, substituting empty string.")
                        return ""
                return val
            
            return ENV_VAR_PATTERN.sub(replace, data)
        return data
    else:
        return data

def load_config(config_path: str = "litmus.yml") -> Dict[str, Any]:
    """
    Load litmus.yml from the root or specified path.
    """
    # If not absolute, assume relative to cwd (should be repo root)
    if not os.path.isabs(config_path):
        config_path = os.path.abspath(config_path)
    
    if not os.path.exists(config_path):
        logger.warning("Config file not found", path=config_path)
        return {}
        
    try:
        with open(config_path, "r") as f:
            raw_data = yaml.safe_load(f)
        
        config = _expand_env_vars(raw_data)
        logger.info("Loaded configuration", path=config_path)
        return config or {}
    except Exception as e:
        logger.error("Failed to load config", error=str(e))
        raise RuntimeError(f"Failed to load {config_path}: {e}")
