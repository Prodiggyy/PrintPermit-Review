"""Exercise the encrypted checkpoint format with an in-memory object store."""

import io
import os
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidTag

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud.durable import Archive


class Bucket:
    def __init__(self):
        self.objects = {}

    def put_object(self, **kwargs):
        key = kwargs["Key"]
        if "IfNoneMatch" in kwargs:
            assert key not in self.objects
        else:
            assert kwargs["IfMatch"] == str(self.objects[key][0])
        version = self.objects.get(key, (0,))[0] + 1
        self.objects[key] = (version, kwargs["Body"].read())
        return {"ETag": str(version)}

    def get_object(self, **kwargs):
        version, body = self.objects[kwargs["Key"]]
        return {
            "ETag": str(version),
            "Body": io.BytesIO(body),
            "ContentLength": len(body),
        }


def fixture_archive(path, bucket):
    obj = Archive.__new__(Archive)
    obj.client = bucket
    obj.root = path
    obj.prefix = "test"
    obj.bucket = "isolated"
    obj.version = {}
    obj.saved = {}
    obj.bootstrap = {}
    obj.key = bytes(range(32))
    return obj


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "botocore.exceptions", SimpleNamespace(ClientError=ValueError)
    )


@pytest.mark.parametrize("legacy", [True, False])
def test_network_roundtrip(tmp_path, monkeypatch, legacy):
    bucket = Bucket()
    src = fixture_archive(tmp_path / "a", bucket)
    db = src.root / "network" / "db"
    db.mkdir(parents=True)
    (db / "001.log").write_bytes(b"private database changes")
    (db / "fnn.log").write_bytes(b"diagnostics")
    (db / "001.sst").write_bytes(b"table")
    os.link(db / "001.sst", db / "002.sst")
    if legacy:
        original = tarfile.open

        def old_archive(*args, **kwargs):
            kwargs.pop("dereference", None)
            return original(*args, **kwargs)

        monkeypatch.setattr(tarfile, "open", old_archive)
    src.persist("network")
    dest = fixture_archive(tmp_path / "b", bucket)
    assert dest.restore("network")
    restored = dest.root / "network" / "db"
    assert (restored / "001.log").read_bytes() == b"private database changes"
    assert not (restored / "fnn.log").exists()
    assert (
        (restored / "001.sst").read_bytes()
        == (restored / "002.sst").read_bytes()
        == b"table"
    )
    assert not (restored / "001.sst").samefile(restored / "002.sst")


def test_changed_ciphertext_writes_nothing(tmp_path):
    bucket = Bucket()
    src = fixture_archive(tmp_path / "source", bucket)
    (src.root / "store").mkdir(parents=True)
    (src.root / "store" / "issuer").write_bytes(b"identity")
    src.persist("store")
    key = src.remote("store")["Key"]
    version, blob = bucket.objects[key]
    bucket.objects[key] = (version, blob[:-1] + bytes([blob[-1] ^ 1]))
    dest = fixture_archive(tmp_path / "destination", bucket)
    with pytest.raises(InvalidTag):
        dest.restore("store")
    assert not dest.root.exists()


def test_stale_writer(tmp_path):
    bucket = Bucket()
    src = fixture_archive(tmp_path / "source", bucket)
    (src.root / "store").mkdir(parents=True)
    file = src.root / "store" / "orders.sqlite"
    file.write_bytes(b"order")
    src.persist("store")
    dest = fixture_archive(tmp_path / "destination", bucket)
    dest.restore("store")
    file.write_bytes(b"two orders")
    src.persist("store")
    (dest.root / "store" / "orders.sqlite").write_bytes(b"conflict")
    with pytest.raises(AssertionError):
        dest.persist("store")


def test_sleep_restore_with_existing_read_only_node_key(tmp_path):
    bucket = Bucket()
    root = tmp_path / "data"
    initial = fixture_archive(root, bucket)
    network = root / "network" / "offckb-nodejs" / "devnet" / "data" / "network"
    network.mkdir(parents=True)
    key = network / "secret_key"
    key.write_bytes(b"saved node identity")
    key.chmod(0o400)
    initial.persist("network")
    for _ in range(3):
        stale = network / "interrupted.tmp"
        stale.write_bytes(b"incomplete")
        restored = fixture_archive(root, bucket)
        assert restored.restore("network")
        assert key.read_bytes() == b"saved node identity"
        assert not stale.exists()
        assert not any(root.glob(".restore-*"))
    key.chmod(0o600)


def test_corrupt_network_keeps_current_directory(tmp_path):
    bucket = Bucket()
    src = fixture_archive(tmp_path, bucket)
    folder = tmp_path / "network"
    folder.mkdir()
    key = folder / "node"
    key.write_bytes(b"identity")
    src.persist("network")
    remote = src.remote("network")["Key"]
    version, body = bucket.objects[remote]
    bucket.objects[remote] = (version, body[:-8])
    with pytest.raises(InvalidTag):
        src.restore("network")
    assert key.read_bytes() == b"identity"
