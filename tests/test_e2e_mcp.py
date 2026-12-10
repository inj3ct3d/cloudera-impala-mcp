"""Gateway (HTTP) + stdio MCP server, exactly the Agent Studio call path."""

import importlib.util
import json
from pathlib import Path


def test_demo_end_to_end():
    path = Path(__file__).parents[1] / "scripts" / "demo_local.py"
    spec = importlib.util.spec_from_file_location("demo_local", path)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)

    whoami, alice_hr, bob_hr, alice_dbs, bob_drop = demo.main()
    assert json.loads(whoami)["username"] == "alice"
    assert "does not have privileges" in alice_hr
    assert json.loads(bob_hr)["row_count"] == 2
    assert json.loads(alice_dbs)["rows"] == [["sales"]]
    assert "read-only" in bob_drop
