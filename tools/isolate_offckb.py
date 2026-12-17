"""Prepare a private copy of OffCKB 0.5.1 for the PrintPermit Windows demo."""

import json
import sys
from pathlib import Path

package = Path(sys.argv[1]).resolve()
assert json.loads((package / "package.json").read_text())["version"] == "0.5.1"
src = package / "build" / "index.js"
text = src.read_text(encoding="utf-8")
changes = [
    (
        "return server.listen(port, () => {",
        "return server.listen(port, '127.0.0.1', () => {",
    ),
    ("127.0.0.1:8114", "127.0.0.1:18514"),
    ("127.0.0.1:18114", "127.0.0.1:18517"),
    ("rpcProxyPort: 28114", "rpcProxyPort: 18516"),
    ("/ip4/0.0.0.0/tcp/8115", "/ip4/127.0.0.1/tcp/18515"),
    ("FIBER_RPC_PORT_BASE = 21713", "FIBER_RPC_PORT_BASE = 22713"),
    ("FIBER_P2P_PORT_BASE = 8343", "FIBER_P2P_PORT_BASE = 18443"),
]
for old, new in changes:
    text = text.replace(old, new)
if sys.platform == "linux":
    # Stagger password-based key loading to keep both nodes within the free host's memory limit.
    launch = "handles.push(spawnFnn(node, manifest.fnn.binary_path, settings));"
    assert text.count(launch) == 1
    text = text.replace(
        launch,
        launch
        + "\nif (handles.length === 1) { yield waitForAllNodeInfo(handles, FNN_RPC_TIMEOUT_MS); }",
    )
(package / "build" / "printpermit.js").write_text(text, encoding="utf-8")
toml = package / "ckb" / "devnet" / "ckb.toml"
config = toml.read_text()
for old, new in changes:
    config = config.replace(old, new)
toml.write_text(config)
