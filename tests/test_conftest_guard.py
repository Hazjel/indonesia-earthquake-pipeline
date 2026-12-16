import pytest

from conftest import empty_tables


class FakeConnection:
    """Answers `select current_database()` with a chosen name and records every statement."""

    def __init__(self, database):
        self.database, self.statements = database, []

    def execute(self, query, *args):
        self.statements.append(query)
        return self

    def fetchone(self):
        return (self.database,)

    def commit(self):
        pass


@pytest.mark.parametrize("database", ["quake", "postgres", "something_else"])
def test_wipe_refuses_any_database_but_the_test_one(database):
    conn = FakeConnection(database)
    with pytest.raises(RuntimeError):
        empty_tables(conn)
    assert not any("truncate" in s for s in conn.statements)
