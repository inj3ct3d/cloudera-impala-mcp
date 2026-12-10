"""CAI Application entry script for the Impala login gateway.

Application settings in CAI:
    Script:  cai/launch_gateway.py   (path relative to project root)
    Env:     IMPALA_HOST, GATEWAY_SHARED_SECRET, ... (see README)
"""

import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Install the package + gateway extras into the application's runtime (quiet, idempotent).
subprocess.run([sys.executable, "-m", "pip", "install", "-q", f"{ROOT}[gateway]"], check=True)

import uvicorn  # noqa: E402

# CAI applications must listen on 127.0.0.1:$CDSW_APP_PORT; the CAI proxy adds SSO + Remote-User.
uvicorn.run(
    "impala_user_mcp.gateway:app",
    host="127.0.0.1",
    port=int(os.environ["CDSW_APP_PORT"]),
    proxy_headers=True,
)
