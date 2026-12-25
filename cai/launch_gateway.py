# CAI Application script: login gateway (impala-login)
# CAI runs this like a notebook, so __file__ is not available and uvicorn must run as its own process.
import os
import subprocess
import sys

ROOT = os.getenv("MCP_HOME", "/home/cdsw/mcp")
PORT = os.environ["CDSW_APP_PORT"]

subprocess.run([sys.executable, "-m", "pip", "install", "-q", ROOT + "[gateway]"], check=True)
subprocess.run([sys.executable, "-m", "uvicorn", "impala_user_mcp.gateway:app", "--host", "127.0.0.1", "--port", PORT, "--proxy-headers"], check=True)
