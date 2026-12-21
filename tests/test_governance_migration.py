"""Legacy governance rows retain history but never receive a guessed cluster."""
from sqlalchemy import create_engine, inspect, text

from kubepilot.audit import store


def test_init_store_upgrades_legacy_requests_without_guessing_cluster(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("""CREATE TABLE change_requests (
            id VARCHAR(36) PRIMARY KEY, namespace VARCHAR(63) NOT NULL,
            workload VARCHAR(253) NOT NULL, proposed_cpu_millicores INTEGER NOT NULL,
            proposed_memory_mib INTEGER NOT NULL, rationale TEXT NOT NULL,
            status VARCHAR(24) NOT NULL, requested_by VARCHAR(255) NOT NULL,
            decided_by VARCHAR(255), decision_note TEXT,
            created_at DATETIME NOT NULL, decided_at DATETIME
        )"""))
        connection.execute(text("""INSERT INTO change_requests
            (id,namespace,workload,proposed_cpu_millicores,proposed_memory_mib,rationale,status,requested_by,created_at)
            VALUES ('legacy','demo','api',50,64,'Old evidence','pending','old-user','2026-01-01')"""))
    monkeypatch.setattr(store, "_engine", engine)
    store.init_store()
    store.init_store()
    columns = {item["name"] for item in inspect(engine).get_columns("change_requests")}
    assert "cluster_id" in columns
    with engine.connect() as connection:
        row = connection.execute(text("SELECT id,status,cluster_id FROM change_requests")).one()
        assert tuple(row) == ("legacy", "pending", None)
    engine.dispose()
