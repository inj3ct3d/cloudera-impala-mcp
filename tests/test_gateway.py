import re

from fastapi.testclient import TestClient

from impala_user_mcp.gateway import app

client = TestClient(app)
KEY = {"X-Gateway-Key": "test-secret"}


def login(user, pw, sso=None):
    headers = {"Remote-User": sso} if sso else {}
    r = client.post("/login", data={"username": user, "password": pw}, headers=headers)
    m = re.search(r"(ius_[A-Za-z0-9_\-]+)", r.text)
    return m.group(1) if m else None, r.text


def test_login_and_per_user_permissions():
    alice, _ = login("alice", "alice123")
    bob, _ = login("bob", "bob123")
    assert alice and bob and alice != bob

    sql = {"sql": "SELECT name, salary FROM hr.salaries"}
    r = client.post("/api/execute", json={"token": alice, **sql}, headers=KEY)
    assert r.status_code == 422 and "does not have privileges" in r.json()["detail"]

    r = client.post("/api/execute", json={"token": bob, **sql}, headers=KEY)
    assert r.status_code == 200 and r.json()["row_count"] == 2 and r.json()["username"] == "bob"


def test_wrong_password_and_sso_mismatch():
    token, page = login("alice", "wrong")
    assert token is None and "올바르지 않습니다" in page
    token, page = login("bob", "bob123", sso="alice")
    assert token is None and "같은 ID만" in page


def test_api_requires_gateway_key_and_valid_token():
    token, _ = login("alice", "alice123")
    assert client.post("/api/whoami", json={"token": token}).status_code == 401
    assert client.post("/api/whoami", json={"token": "ius_fake"}, headers=KEY).status_code == 401
    r = client.post("/api/whoami", json={"token": token}, headers=KEY)
    assert r.json()["username"] == "alice"


def test_write_blocked_and_logout():
    token, _ = login("alice", "alice123")
    r = client.post("/api/execute", json={"token": token, "sql": "DROP TABLE sales.orders"}, headers=KEY)
    assert r.status_code == 400
    client.post("/logout", data={"token": token})
    assert client.post("/api/whoami", json={"token": token}, headers=KEY).status_code == 401
