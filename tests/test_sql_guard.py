import pytest

from impala_user_mcp.sql_guard import QueryRejected, check_identifier, check_read_only


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.orders",
        "  select 1;  ",
        "-- comment\nSHOW TABLES",
        "WITH t AS (SELECT 1) SELECT * FROM t",
        "DESCRIBE sales.orders",
        "SELECT ';' AS semi",
    ],
)
def test_allowed(sql):
    assert check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE x",
        "INSERT INTO t VALUES (1)",
        "SELECT 1; DROP TABLE x",
        "WITH t AS (SELECT 1) INSERT INTO x SELECT * FROM t",
        "/* hi */ DELETE FROM t",
        "",
    ],
)
def test_rejected(sql):
    with pytest.raises(QueryRejected):
        check_read_only(sql)


def test_identifier():
    assert check_identifier("sales.orders") == "sales.orders"
    with pytest.raises(QueryRejected):
        check_identifier("sales; drop table x")
