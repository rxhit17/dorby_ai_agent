import os
import sys
from pathlib import Path

# Tests always run OFFLINE, even when .env holds real keys: no Langfuse traces, no LLM calls.
# (Set before any project module is imported; python-dotenv never overrides these.)
os.environ["LANGFUSE_DISABLED"] = "1"
os.environ["LLM_PROVIDER"] = "none"
os.environ["EXTRACTION_MODE"] = "rules"

sys.path.insert(0, str(Path(__file__).resolve().parent))
