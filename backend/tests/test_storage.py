"""Startup warnings for data that won't survive a deploy"""

import storage
import store


def test_tmp_database_and_uploads_warn(monkeypatch):
    monkeypatch.setattr(store, "DATABASE_PATH", "/tmp/smartland.db")
    monkeypatch.setattr(storage, "files", storage.LocalStorage("/tmp/uploads"))
    warnings = storage.durability_warnings()
    assert any("DATABASE_PATH" in w for w in warnings)
    assert any("STORAGE_BUCKET" in w for w in warnings)


def test_cloud_run_without_litestream_or_bucket_warns(monkeypatch, tmp_path):
    monkeypatch.setenv("K_SERVICE", "smartland-web")
    monkeypatch.delenv("LITESTREAM_REPLICA_URL", raising=False)
    monkeypatch.setattr(store, "DATABASE_PATH", "/data/smartland.db")
    monkeypatch.setattr(storage, "files", storage.LocalStorage(str(tmp_path)))
    warnings = storage.durability_warnings()
    assert any("LITESTREAM_REPLICA_URL" in w for w in warnings)
    assert any("STORAGE_BUCKET" in w for w in warnings)


def test_cloud_run_with_litestream_and_bucket_is_quiet(monkeypatch):
    class FakeBucket:
        pass

    monkeypatch.setenv("K_SERVICE", "smartland-web")
    monkeypatch.setenv("LITESTREAM_REPLICA_URL", "gcs://bucket/db")
    monkeypatch.setattr(store, "DATABASE_PATH", "/data/smartland.db")
    monkeypatch.setattr(storage, "files", FakeBucket())
    assert storage.durability_warnings() == []


def test_local_run_is_quiet(monkeypatch, tmp_path):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setattr(store, "DATABASE_PATH", str(tmp_path / "smartland.db"))
    monkeypatch.setattr(storage, "files", storage.LocalStorage(str(tmp_path / "uploads")))
    assert storage.durability_warnings() == []
