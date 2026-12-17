"""Start the native Windows devnet and the PrintPermit review server."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
default_state = PROJECT / ".local"


def archive(url: str, path: Path, checksum: str):
    if not path.exists():
        subprocess.run(
            ["curl.exe", "-fLsS", "--retry", "2", url, "-o", str(path)], check=True
        )
    if hashlib.file_digest(path.open("rb"), "sha256").hexdigest() != checksum:
        raise SystemExit(f"Unexpected checksum for {path.name}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=default_state)
    parser.add_argument("--node", help="Path to Node 22 or newer")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument("--studio-code", action="store_true")
    parser.add_argument("--stop-devnet", action="store_true")
    parser.add_argument("--devnet-only", action="store_true")
    args = parser.parse_args()
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    data = state / "review-store"
    if args.studio_code:
        path = data / "studio.access"
        if not path.is_file():
            raise SystemExit("Start the app once to initialize the studio.")
        print(path.read_bytes().hex())
        return
    node = args.node or shutil.which("node")
    if not node and (state / "node-path.txt").is_file():
        saved = Path((state / "node-path.txt").read_text(encoding="utf-8-sig").strip())
        if saved.name.lower() == "node.exe" and saved.is_file():
            node = str(saved)
    if not node:
        raise SystemExit("Supply --node with the path to a Node 22+ executable.")
    major = int(
        subprocess.check_output([node, "--version"], text=True)
        .strip()
        .lstrip("v")
        .split(".")[0]
    )
    if major < 22:
        raise SystemExit("Node 22 or newer is required.")
    env = dict(os.environ)
    env["PATH"] = str(Path(node).resolve().parent) + os.pathsep + env.get("PATH", "")
    offenv = dict(
        env, LOCALAPPDATA=str(state / "offdata"), APPDATA=str(state / "offdata")
    )
    env["PRINTPERMIT_DATA"] = str(data)
    package = state / "chain/node_modules/@offckb/cli"
    manager = package / "build/printpermit.js"
    if args.stop_devnet:
        if manager.is_file():
            subprocess.run([node, manager, "node", "stop"], env=offenv, check=True)
        return
    py = state / "venv/Scripts/python.exe"
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(state / "venv")], check=True)
        subprocess.run(
            [py, "-m", "pip", "install", "-r", PROJECT / "requirements.txt"], check=True
        )
    if not manager.exists():
        tgz = state / "npm.tgz"
        archive(
            "https://registry.npmjs.org/npm/-/npm-10.9.4.tgz",
            tgz,
            "4bfba8a0c823024d1926ec9d97a37a00eb60fd2adf44b3d34a686fc32e8f51e4",
        )
        subprocess.run(["tar", "-xzf", tgz, "-C", state], check=True)
        subprocess.run(
            [
                node,
                state / "package/bin/npm-cli.js",
                "install",
                "--prefix",
                state / "chain",
                "--cache",
                state / "npm-cache",
                "--no-audit",
                "--no-fund",
                "@offckb/cli@0.5.1",
            ],
            env=env,
            check=True,
        )
        subprocess.run([py, PROJECT / "tools/isolate_offckb.py", package], check=True)
    ckb = state / "ckb_v0.208.0_x86_64-pc-windows-msvc/ckb.exe"
    if not ckb.is_file():
        z = state / "ckb.zip"
        archive(
            "https://github.com/nervosnetwork/ckb/releases/download/v0.208.0/ckb_v0.208.0_x86_64-pc-windows-msvc.zip",
            z,
            "60b52a4c9b81817f6cda57c9292d004c9ac93597fad2dc6dc0be0389ff03f7da",
        )
        subprocess.run(["tar", "-xf", z, "-C", state], check=True)
    fnn = state / "offdata/offckb-nodejs/Data/bins/fnn/0.9.0"
    if not (fnn / "fnn.exe").is_file():
        tgz = state / "fnn.tar.gz"
        archive(
            "https://github.com/nervosnetwork/fiber/releases/download/v0.9.0/fnn_v0.9.0-x86_64-windows.tar.gz",
            tgz,
            "b9eb9d3a63e082aca9fcdfbe0260b54edbabee987050fde1467fa5fe15b9c480",
        )
        fnn.mkdir(parents=True, exist_ok=True)
        subprocess.run(["tar", "-xzf", tgz, "-C", fnn], check=True)
    pidfile = state / "offdata/offckb-nodejs/Data/devnet/data/logs/daemon.pid"
    active = False
    if pidfile.is_file():
        d = json.loads(pidfile.read_text())
        if (
            Path(d.get("scriptPath", "")).resolve() == manager
            and d.get("status") == "running"
        ):
            import socket

            try:
                with socket.create_connection(("127.0.0.1", 18514), timeout=2):
                    active = True
            except OSError:
                pass
    if not active:
        subprocess.run(
            [node, manager, "node", "--fiber", "--binary-path", ckb, "--daemon"],
            env=offenv,
            check=True,
        )
    subprocess.run([py, PROJECT / "tools/channel.py"], env=env, check=True)
    if args.devnet_only:
        return
    print(f"PrintPermit: http://127.0.0.1:{args.port}/", flush=True)
    subprocess.run(
        [py, PROJECT / "app.py", "--port", str(args.port)], env=env, check=True
    )


if __name__ == "__main__":
    main()
