"""Central configuration for the RCA agent."""
import os

# Directory holding the exported Rancher pod logs (designer-server replicas).
# The agent's built-in Read/Grep/Glob tools operate here (set as cwd), and the
# custom log tools read these files directly.
LOG_DIR = os.environ.get("RCA_LOG_DIR", r"D:\Rancher-Logs\Logs")

# Model alias. Leave as None to use the bundled CLI's default model, or set an
# explicit alias (e.g. "claude-opus-4-8") if your CLI version supports it.
MODEL = os.environ.get("RCA_MODEL") or None
