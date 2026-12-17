"""Private, single-instance PrintPermit host. Only the web port is routed."""

import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from flask import abort, jsonify, redirect, render_template, request, send_file, session
from waitress import create_server

from app import create_app
from fiber import BUYER, SELLER, UNIT, Fiber, NodeUnavailable, RpcRejected, rpc
from ledger import clock, period, price

GENESIS = "0xd4cef48181d67b02e518b4628aa094f6f48396e2b417d78fbe652a2e816bbf3d"
DATA = Path("/data")
STORE = DATA / "store"
MANAGER = Path("/opt/chain/node_modules/@offckb/cli/build/printpermit.js")


class EvaluationFiber(Fiber):
    network = "Devnet · Evaluation only"


def configuration():
    name = (
        (os.environ.get("PP_HOST") or os.environ.get("RAILWAY_PUBLIC_DOMAIN", ""))
        .lower()
        .strip()
    )
    if not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name
    ):
        raise RuntimeError("Supply the public HTTPS hostname without a scheme or path.")
    os.environ["PP_HOST"] = name
    buyer = os.environ.get("PP_SHOP_ACCESS", "")
    studio = os.environ.get("PP_STUDIO_ACCESS", "")
    if buyer == studio or any(
        not re.fullmatch(r"[a-zA-Z0-9_-]{24,128}", c) for c in (buyer, studio)
    ):
        raise RuntimeError(
            "Configure distinct random access codes for the shop and studio."
        )
    return name, studio


def check_persistence(root):
    marker = root / "issuer"
    files = [
        "orders.sqlite",
        "designer.key",
        "vault.key",
        "session.key",
        "shop.identity",
    ]
    if marker.exists() or (root / "orders.sqlite").exists():
        if not all((root / f).is_file() and (root / f).stat().st_size for f in files):
            raise RuntimeError(
                "Private data is incomplete. Restore the store backup before starting."
            )
        with sqlite3.connect(
            (root / "orders.sqlite").as_uri() + "?mode=ro", uri=True
        ) as db:
            if db.execute("pragma quick_check").fetchone()[0] != "ok":
                raise RuntimeError("The order database needs recovery.")
            if (
                marker.exists()
                and not db.execute(
                    "select 1 from models where id='helix-desk-cup'"
                ).fetchone()
            ):
                raise RuntimeError("The store does not match the issuer record.")
    else:
        root.mkdir(parents=True, exist_ok=True)
        if not (root / "shop.identity").exists():
            (root / "shop.identity").write_bytes(secrets.token_bytes(32))


def web_app(root, media=None):
    hostname, studio = configuration()
    check_persistence(root)
    app = create_app(root, EvaluationFiber(), studio_access=studio)
    marker = root / "issuer"
    pub = app.extensions["ledger"].pub
    if marker.exists():
        if marker.read_text() != pub:
            raise RuntimeError("The issuer key changed. Restore the original key.")
    else:
        marker.write_text(pub)
    app.config["TRUSTED_HOSTS"] = [hostname, "healthcheck.railway.app", "127.0.0.1"]
    app.config["SESSION_COOKIE_NAME"] = "__Host-printpermit"
    app.jinja_env.globals["hosted_demo"] = bool(media)
    app.jinja_env.globals["invite_only"] = True

    @app.before_request
    def private_access():
        if request.endpoint == "health":
            return None
        if request.host.split(":")[0] != hostname:
            abort(404)
        if request.endpoint == "static" or request.endpoint in {
            "shop_login",
            "login",
            "issuer",
            "verify",
            "demo",
            "video",
            "evidence",
            "hosted_check",
            "listing",
            "collection",
            "licensing",
            "public_review",
            "quote",
        }:
            return None
        if request.path.startswith("/studio"):
            if not session.get("designer"):
                return (
                    redirect("/studio/login", 303)
                    if request.method == "GET"
                    else abort(403)
                )
            return None
        if session.get("buyer_authorized"):
            return None
        if request.endpoint == "cover":
            if not session.get("designer"):
                cid = request.view_args["cid"]
                with app.extensions["ledger"].db() as db:
                    published = db.execute(
                        "select 1 from models where published=1 and json_extract(data,'$.cover')=?",
                        ("/covers/" + cid,),
                    ).fetchone()
                if not published:
                    abort(404)
            return None
        if request.method != "GET" or request.path.endswith("/status"):
            abort(403)
        return redirect("/shop/login", 303)

    @app.get("/review/<model>")
    def public_review(model):
        quantity = request.args.get("copies", 3, type=int)
        if not 1 <= quantity <= 10000:
            abort(400)
        ledger = app.extensions["ledger"]
        with ledger.db() as db:
            m = ledger.model(db, model)
        if session.get("buyer_authorized"):
            return redirect(f"/m/{m['id']}?copies={quantity}", 303)
        session["resume_listing"] = [m["id"], quantity]
        # Preview the exact checkout calculation without changing the buyer's ledger.
        examples = [("First order", 0)]
        if m["cap"]:
            last = (m["cap"] - 1) // m["unit"] * m["unit"]
            if last:
                examples.append(("Near the cap", last))
            examples.append(("Cap reached", m["cap"]))
        scenarios = []
        for label, paid in examples:
            amount, unlimited = price(m, paid, quantity)
            scenarios.append(
                {
                    "label": label,
                    "paid": paid,
                    "amount": amount,
                    "saved": m["unit"] * quantity - amount,
                    "unlimited": unlimited,
                }
            )
        return render_template(
            "public_review.html",
            m=m,
            quantity=quantity,
            scenarios=scenarios,
            end=period(clock())[1],
        )

    @app.after_request
    def extra_headers(res):
        res.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        res.headers["Strict-Transport-Security"] = "max-age=604800"
        return res

    @app.get("/healthz")
    def health():
        if shutil.disk_usage(root).free < 80 * 1024 * 1024:
            return jsonify(ready=False), 503
        return jsonify(ready=True)

    if media:

        @app.get("/demo/")
        def demo():
            return render_template("demo.html")

        @app.get("/media/walkthrough.mp4")
        def video():
            return send_file(
                media / "walkthrough.mp4", mimetype="video/mp4", conditional=True
            )

        @app.get("/media/payment-evidence.json")
        def evidence():
            return send_file(media / "payment-evidence.json", as_attachment=True)

        @app.get("/media/hosted-check.json")
        def hosted_check():
            return send_file(media / "hosted-check.json", as_attachment=True)

    return app


def ensure_channel():
    buyer = rpc(BUYER, "node_info")
    seller = rpc(SELLER, "node_info")
    if (
        buyer["chain_hash"] != GENESIS
        or seller["chain_hash"] != GENESIS
        or buyer["pubkey"] == seller["pubkey"]
    ):
        raise RuntimeError("Payment nodes do not match the required isolated devnet.")
    chans = [
        c
        for c in rpc(BUYER, "list_channels", {})["channels"]
        if c["pubkey"] == seller["pubkey"]
    ]
    if not chans:
        rpc(
            BUYER,
            "open_channel",
            {
                "pubkey": seller["pubkey"],
                "funding_amount": hex(4000 * UNIT),
                "public": True,
            },
        )
        return False
    return any(
        c["state"]["state_name"] == "ChannelReady"
        and c.get("funding_udt_type_script") is None
        and int(c["local_balance"], 16) > 0
        for c in chans
    )


def manage_network(stop, ready, archive, wake):
    from botocore.exceptions import BotoCoreError, ClientError

    allowed = {
        "HOME",
        "PATH",
        "LANG",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "TMPDIR",
        "TOKIO_WORKER_THREADS",
        "RAYON_NUM_THREADS",
        "NODE_OPTIONS",
    }
    env = {k: v for k, v in os.environ.items() if k in allowed}
    while not stop.is_set():
        if not wake.wait(1):
            continue
        wake.clear()
        print("Starting the two Fiber nodes.", flush=True)
        process = subprocess.Popen(
            [
                "node",
                str(MANAGER),
                "node",
                "--fiber",
                "--fiber-nodes",
                "2",
                "--binary-path",
                "/opt/ckb/ckb",
                "--fnn-binary-path",
                "/opt/fiber/fnn",
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        def errors(stream):
            for line in stream:
                low = line.lower()
                for term in (
                    b"out of memory",
                    b"permission denied",
                    b"not found",
                    b"no such file",
                    b"timed out",
                    b"failed to start",
                    b"not ready",
                    b"error while loading",
                    b"not executable",
                    b"eaddrinuse",
                    b"requires",
                    b"invalid config",
                ):
                    if term in low:
                        print("Devnet diagnostic:", term.decode(), flush=True)
                        break

        threading.Thread(target=errors, args=(process.stdout,), daemon=True).start()
        healthy = False
        try:
            # OffCKB manages its own child processes. Never discard a store to retry.
            deadline = time.monotonic() + 280
            last_open = 0.0
            while not stop.wait(3):
                if process.poll() is not None:
                    print("Node group stopped, exit", process.returncode, flush=True)
                    events = Path("/sys/fs/cgroup/memory.events")
                    if events.exists():
                        print(
                            "Memory:", events.read_text().replace("\n", " "), flush=True
                        )
                    break
                try:
                    if not ready.is_set():
                        # Allow an accepted funding request to appear before another attempt.
                        if time.monotonic() - last_open < 15:
                            continue
                        if ensure_channel():
                            wake.clear()
                            ready.set()
                            healthy = True
                            archive.last = time.monotonic()
                            print("Private payment channel ready.", flush=True)
                        else:
                            last_open = time.monotonic()
                    else:
                        rpc(BUYER, "node_info")
                        rpc(SELLER, "node_info")
                        deadline = time.monotonic() + 280
                        with archive.lock:
                            if time.monotonic() - archive.last > 105:
                                ready.clear()
                                break
                except (NodeUnavailable, RpcRejected, LookupError):
                    pass
                if time.monotonic() > deadline:
                    break
        finally:
            ready.clear()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                    if healthy:
                        try:
                            archive.persist("network")
                        except (BotoCoreError, ClientError, OSError) as err:
                            # Keep serving paid files and retry from the same disk on the next pause.
                            print(
                                "Network checkpoint needs retry.",
                                type(err).__name__,
                                flush=True,
                            )
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
        if not stop.is_set() and not healthy:
            print("Rechecking the payment network.", flush=True)
            stop.wait(15)


def restore_and_run(stop, ready, archive, wake):
    from tarfile import TarError

    from botocore.exceptions import BotoCoreError, ClientError
    from cryptography.exceptions import InvalidTag

    # Keep the catalogue, receipt verification and paid downloads available
    # independently of the payment nodes. Never reinitialize on a read error.
    while not stop.is_set():
        try:
            if archive.restore("network"):
                print("Restored payment network.", flush=True)
            else:
                wake.set()
            break
        except (
            BotoCoreError,
            ClientError,
            OSError,
            InvalidTag,
            RuntimeError,
            TarError,
            EOFError,
        ) as exc:
            print("Payment restore needs retry.", type(exc).__name__, flush=True)
            stop.wait(30)
    if not stop.is_set():
        manage_network(stop, ready, archive, wake)


def main():
    os.umask(0o077)
    from durable import Archive

    if os.getuid() == 0:
        os.chown(DATA, 10001, 10001)
        os.chmod(DATA, 0o700)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    if not os.access(DATA, os.W_OK):
        raise RuntimeError("The persistent volume needs write access for UID 10001.")
    import fcntl

    lock = (DATA / "instance.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    archive = Archive(DATA)
    if archive.restore("store"):
        print("Restored private shop.", flush=True)
    app = web_app(STORE, BASE / "media")
    archive.persist("store")
    stop, ready, wake = threading.Event(), threading.Event(), threading.Event()
    archive.last = time.monotonic()
    from botocore.exceptions import BotoCoreError, ClientError
    from flask import g

    @app.before_request
    def preserve():
        if request.endpoint in {
            "static",
            "health",
            "demo",
            "evidence",
            "video",
            "issuer",
        }:
            return None
        if session.get("buyer_authorized") and request.endpoint in {
            "listing",
            "quote",
            "checkout",
            "status",
            "pay",
            "network",
            "restore",
        }:
            archive.last = time.monotonic()
            if not ready.is_set():
                wake.set()
        if (
            request.method == "POST"
            and request.endpoint not in {"shop_login", "login", "verify"}
            and (request.endpoint != "quote" or session.get("buyer_authorized"))
        ) or request.endpoint in {"status", "checkout"}:
            archive.lock.acquire()
            g.locked = True
            if request.endpoint == "pay" and not ready.is_set():
                return jsonify(
                    error="The private test network is starting. Your order is saved. Try again shortly.",
                    warming=True,
                ), 503

    @app.after_request
    def checkpoint(response):
        if getattr(g, "locked", False):
            try:
                archive.persist("store")
            except (BotoCoreError, ClientError, OSError) as err:
                print("Checkpoint needs retry.", type(err).__name__, flush=True)
                return app.make_response(
                    (
                        jsonify(
                            error="Storage is catching up. Reopen this same order in a moment."
                        ),
                        503,
                    )
                )
        return response

    @app.teardown_request
    def unlock(_err):
        if getattr(g, "locked", False):
            g.locked = False
            archive.lock.release()

    @app.get("/network-ready")
    def network():
        if not session.get("buyer_authorized"):
            abort(403)
        return jsonify(ready=ready.is_set())

    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    service = threading.Thread(
        target=restore_and_run, args=(stop, ready, archive, wake), daemon=True
    )
    service.start()
    try:
        server = create_server(
            app,
            host="0.0.0.0",
            port=int(os.environ.get("PORT", "8080")),
            url_scheme="https",
            threads=4,
            max_request_body_size=30 * 1024 * 1024,
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        print("PrintPermit is ready for HTTPS requests.", flush=True)
        while not stop.wait(1):
            if not thread.is_alive() or not service.is_alive():
                raise RuntimeError("A required service stopped.")
        server.close()
    finally:
        stop.set()
        service.join(22)
        lock.close()


if __name__ == "__main__":
    main()
