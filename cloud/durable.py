"""Encrypted cloud checkpoints for a single-replica devnet demonstration."""

import hashlib
import os
import secrets
import shutil
import tarfile
import tempfile
import threading
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class Archive:
    def __init__(self, root):
        from botocore.config import Config
        from botocore.session import get_session

        conf = {
            name: os.environ["PP_S3_" + name]
            for name in (
                "BUCKET",
                "ENDPOINT",
                "REGION",
                "ACCESS_KEY_ID",
                "SECRET_ACCESS_KEY",
            )
        }
        self.root = root
        self.key = hashlib.sha256(
            os.environ["PP_STORAGE_KEY"].strip().encode()
        ).digest()
        self.bucket = conf["BUCKET"]
        self.prefix = os.environ.get("PP_STATE", "demostore")
        if not self.prefix.isalnum() or len(os.environ["PP_STORAGE_KEY"].strip()) < 32:
            raise RuntimeError("Missing private storage configuration.")
        self.client = get_session().create_client(
            "s3",
            region_name=conf["REGION"],
            endpoint_url=conf["ENDPOINT"],
            aws_access_key_id=conf["ACCESS_KEY_ID"],
            aws_secret_access_key=conf["SECRET_ACCESS_KEY"],
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "virtual"},
                connect_timeout=6,
                read_timeout=45,
                retries={"max_attempts": 2},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        self.lock = threading.RLock()
        self.saved = {}
        self.version = {}
        self.bootstrap = {
            hashlib.sha256(f.read_bytes()).hexdigest() + ".stl": f
            for f in (Path(__file__).resolve().parents[1] / "fixtures").glob("*.stl")
        }

    def remote(self, name):
        version = 2 if name == "network" else 1
        return {"Bucket": self.bucket, "Key": f"{self.prefix}/{name}.v{version}"}

    def files(self, name):
        for p in (self.root / name).rglob("*"):
            if (
                p.is_file()
                and not p.is_symlink()
                and p.name not in self.bootstrap
                and not p.name.endswith((".tmp", ".pid"))
                and p.name not in {"fnn.log", "ckb.log", "LOG", "LOCK"}
                and not p.name.startswith("LOG.old.")
            ):
                yield p

    def stamp(self, name):
        return sorted(
            (str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in self.files(name)
        )

    def restore(self, name):
        from botocore.exceptions import ClientError

        path = self.root / name
        try:
            reply = self.client.get_object(**self.remote(name))
        except ClientError as exc:
            if exc.response["Error"].get("Code") not in {
                "404",
                "NoSuchKey",
                "NotFound",
            }:
                raise
            if (path / "orders.sqlite").exists():
                raise RuntimeError("Private storage is missing the existing store.")
            return False
        with tempfile.TemporaryFile() as cipher, tempfile.TemporaryFile() as plain:
            body = reply["Body"]
            try:
                while chunk := body.read(262144):
                    cipher.write(chunk)
            finally:
                body.close()
            total = cipher.tell()
            if total < 28 or total != reply["ContentLength"]:
                raise RuntimeError("Incomplete checkpoint.")
            cipher.seek(-16, 2)
            tag = cipher.read()
            cipher.seek(0)
            dec = Cipher(
                algorithms.AES(self.key), modes.GCM(cipher.read(12), tag)
            ).decryptor()
            dec.authenticate_additional_data(self.remote(name)["Key"].encode())
            remaining = total - 28
            while remaining:
                block = cipher.read(min(262144, remaining))
                plain.write(dec.update(block))
                remaining -= len(block)
            plain.write(dec.finalize())
            plain.seek(0)
            # A sleeping instance keeps its disk, including read-only CKB keys.
            # Extract into a private sibling, never over an existing database.
            self.root.mkdir(parents=True, exist_ok=True)
            with (
                tempfile.TemporaryDirectory(dir=self.root, prefix=".restore-") as temp,
                tarfile.open(fileobj=plain, mode="r:gz") as bundle,
            ):
                stage = Path(temp)
                extracted = set()
                for member in bundle:
                    if (
                        not member.name.startswith(name + "/")
                        or ".." in Path(member.name).parts
                        or "\\" in member.name
                        or member.name in extracted
                    ):
                        raise RuntimeError("Unexpected checkpoint entry.")
                    if member.isfile():
                        bundle.extract(member, path=stage, filter="data")
                    elif (
                        name == "network"
                        and member.islnk()
                        and member.linkname in extracted
                    ):
                        # Earlier network archives can contain RocksDB hard links.
                        # Copy only a previously authenticated file within this archive.
                        target = stage / member.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(stage / member.linkname, target)
                    else:
                        raise RuntimeError(
                            "Unsupported checkpoint entry type " + repr(member.type)
                        )
                    extracted.add(member.name)
                candidate = stage / name
                if not extracted or not candidate.is_dir():
                    raise RuntimeError("Empty checkpoint.")
                if name == "store":
                    if not (candidate / "orders.sqlite").is_file():
                        raise RuntimeError("Checkpoint lacks the order database.")
                    (candidate / "assets").mkdir(exist_ok=True)
                    for asset, src in self.bootstrap.items():
                        shutil.copyfile(src, candidate / "assets" / asset)
                previous = stage / "previous"
                if path.is_symlink():
                    raise RuntimeError("Invalid data directory.")
                if path.exists():
                    path.rename(previous)
                try:
                    candidate.rename(path)
                except OSError:
                    if previous.exists():
                        previous.rename(path)
                    raise
        self.version[name] = reply["ETag"]
        self.saved[name] = self.stamp(name)
        return True

    def persist(self, name):
        stamp = self.stamp(name)
        if stamp == self.saved.get(name):
            return
        nonce = secrets.token_bytes(12)
        enc = Cipher(algorithms.AES(self.key), modes.GCM(nonce)).encryptor()
        enc.authenticate_additional_data(self.remote(name)["Key"].encode())
        with tempfile.TemporaryFile() as plain, tempfile.TemporaryFile() as cipher:
            with tarfile.open(
                mode="w:gz", fileobj=plain, compresslevel=1, dereference=True
            ) as bundle:
                for path in self.files(name):
                    bundle.add(
                        path,
                        arcname=path.relative_to(self.root).as_posix(),
                        recursive=False,
                    )
            plain.seek(0)
            cipher.write(nonce)
            while block := plain.read(262144):
                cipher.write(enc.update(block))
            cipher.write(enc.finalize())
            cipher.write(enc.tag)
            cipher.seek(0)
            match = (
                {"IfMatch": self.version[name]}
                if name in self.version
                else {"IfNoneMatch": "*"}
            )
            reply = self.client.put_object(
                **self.remote(name),
                Body=cipher,
                ContentType="application/octet-stream",
                **match,
            )
            self.version[name] = reply["ETag"]
        self.saved[name] = stamp
        print("Encrypted checkpoint saved.", name, flush=True)
