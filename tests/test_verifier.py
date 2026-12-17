"""Check the standalone verifier against the signed example and the public test STL."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "fixtures/example-permit.json"
MODEL = ROOT / "fixtures/helix-v1.stl"
KEY = "d1e7067cf0e8fd91f6789393e496ad80b648285b472fc9d4931230a986ec6db2"


def verify(record=EXAMPLE, model=MODEL, key=KEY):
    return subprocess.run(
        [
            sys.executable,
            ROOT / "tools/verify_permit.py",
            record,
            "--public-key",
            key,
            "--stl",
            model,
        ],
        text=True,
        capture_output=True,
        check=False,
    )


def test_matched_pair():
    result = verify()
    assert result.returncode == 0
    assert "3 physical copies" in result.stdout
    assert "STL matches" in result.stdout


def test_changed_file(tmp_path):
    path = tmp_path / "different.stl"
    data = bytearray(MODEL.read_bytes())
    data[-1] ^= 1
    path.write_bytes(data)
    result = verify(model=path)
    assert result.returncode != 0
    assert "STL does not match" in result.stderr


def test_changed_quantity(tmp_path):
    record = json.loads(EXAMPLE.read_bytes())
    record["permit"]["agreement"]["quantity"] = 4
    path = tmp_path / "different.json"
    path.write_text(json.dumps(record), encoding="utf8")
    result = verify(record=path)
    assert result.returncode != 0
    assert "Verification failed" in result.stderr


def test_different_issuer():
    result = verify(key="00" * 32)
    assert result.returncode != 0
    assert "Verification failed" in result.stderr
