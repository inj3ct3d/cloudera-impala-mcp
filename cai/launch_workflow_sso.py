# CAI Application script: deployed Agent Studio workflow app with the SSO proxy in front.
# APP_DATA_DIR is set by Agent Studio and points to the deployed workflow folder.
import os
import subprocess
import sys

ROOT = os.getenv("MCP_HOME", "/home/cdsw/mcp")
ORIGINAL = os.path.join(os.environ["APP_DATA_DIR"], "run-app.py")

subprocess.run([sys.executable, os.path.join(ROOT, "cai", "run_app_sso.py"), ORIGINAL], check=True)
