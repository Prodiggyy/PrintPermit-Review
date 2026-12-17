"""Run a disposable demo through the Flask routes, on the pinned two-node local devnet."""

import argparse
import base64
import copy
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

src = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(src))
from app import create_app
from fiber import BUYER, SELLER, UNIT, rpc
from ledger import canonical


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def roles():
    nodes = [rpc(p, "node_info") for p in (BUYER, SELLER)]
    assert nodes[0]["pubkey"] != nodes[1]["pubkey"]
    assert all(
        n["chain_hash"]
        == "0xd4cef48181d67b02e518b4628aa094f6f48396e2b417d78fbe652a2e816bbf3d"
        for n in nodes
    )
    return nodes


def balances(nodes):
    amounts = []
    for i, port in enumerate((BUYER, SELLER)):
        active = [
            c
            for c in rpc(port, "list_channels", {})["channels"]
            if c["pubkey"] == nodes[1 - i]["pubkey"]
            and c["state"]["state_name"] == "ChannelReady"
            and c.get("funding_udt_type_script") is None
        ]
        assert len(active) == 1
        amounts.append(int(active[0]["local_balance"], 16))
    return amounts


def quote(c, mid, qty):
    page = c.get("/m/" + mid + "?copies=" + str(qty))
    assert page.status_code == 200
    token = re.search(r'name="csrf-token" content="([^"]+)"', page.text)[1]
    stamp = re.search(r'data-stamp="([^"]+)"', page.text)[1]
    resp = c.post(
        "/quotes",
        headers={"X-CSRF-Token": token},
        json={"quantity": qty, "stamp": stamp, "model": mid},
    )
    assert resp.status_code == 200
    return resp.json["url"], token


def shop(app, name):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["shop"] = name
    return c


def run(folder, base):
    nodes = roles()

    def balances_for_trial():
        return balances(nodes)

    app = create_app(folder)
    app.testing = True
    a, b = shop(app, "example-shop-A"), shop(app, "example-shop-B")
    original = balances_for_trial()
    key = a.get("/issuer.json").json["public_key"]
    verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))

    def signed(envelope):
        try:
            verifier.verify(
                base64.b64decode(envelope["signature"]), canonical(envelope["permit"])
            )
            return True
        except InvalidSignature:
            return False

    cup = "helix-desk-cup"
    jobs = [
        (a, cup, 3, 6),
        (a, cup, 11, 22),
        (a, cup, 3, 2),
        (a, cup, 8, 0),
        (b, cup, 3, 6),
        (a, "arc-card-rest", 3, 3),
    ]
    results = []
    paid = []
    monthly, initial, cupdata = "", "", b""
    t = time.monotonic()
    for i, (c, mid, qty, expected) in enumerate(jobs):
        before = balances_for_trial()
        url, csrf = quote(c, mid, qty)
        file_url = url + "/stl"
        assert c.get(url).status_code == 200
        if not expected:
            assert (
                url == monthly
                and c.get(file_url).data == cupdata
                and balances_for_trial() == before
            )
            results.append(
                {
                    "shop": "A",
                    "model": mid,
                    "copies": qty,
                    "paid_CKB": 0,
                    "reused_monthly_permit": True,
                    "channel_change_CKB": 0,
                }
            )
            print(
                "8 additional copies covered, same permit, no channel change",
                flush=True,
            )
            continue
        assert c.get(file_url).status_code == 403
        assert (b if c == a else a).get(file_url).status_code == 404
        start = time.perf_counter()
        post = c.post(url + "/pay", headers={"X-CSRF-Token": csrf}, json={})
        assert post.status_code == 200, post.status_code
        for _ in range(80):
            status = c.get(url + "/status").json["status"]
            if status == "settled":
                break
            time.sleep(0.5)
        assert status == "settled", status
        file = c.get(file_url)
        ms = round((time.perf_counter() - start) * 1000)
        assert file.status_code == 200
        envelope = c.get("/permits/" + url.split("/")[-1] + "/signed.json").json
        assert signed(envelope)
        p = envelope["permit"]
        q = p["agreement"]
        assert (
            q["quantity"] == qty
            and q["amount"] == expected * UNIT
            and q["listing"]["hash"] == digest(file.data)
        )
        assert q["unlimited"] == (i == 2)
        assert p["fee"] == 0
        h = p["payment_hash"]
        assert h not in paid
        paid.append(h)
        arg = {"payment_hash": "0x" + h}
        payment = rpc(BUYER, "get_payment", arg)
        invoice = rpc(SELLER, "get_invoice", arg)
        assert (
            payment["status"] == "Success"
            and invoice["status"] == "Paid"
            and int(invoice["invoice"]["amount"], 16) == expected * UNIT
        )
        for _ in range(20):
            after = balances_for_trial()
            if before[0] - after[0] == after[1] - before[1] == q["amount"]:
                break
            time.sleep(0.25)
        assert before[0] - after[0] == after[1] - before[1] == q["amount"]
        other = b if c == a else a
        assert other.get(file_url).status_code == 404
        altered = copy.deepcopy(envelope)
        altered["permit"]["agreement"]["quantity"] += 1
        assert not signed(altered)
        assert (
            digest(file.data[:-1] + bytes([file.data[-1] ^ 1])) != q["listing"]["hash"]
        )
        assert c.get(file_url).data == file.data and balances_for_trial() == after
        if i == 0:
            cupdata = file.data
            (base / "purchase.stl").write_bytes(cupdata)
            (base / "demo-permit.json").write_text(
                json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf8"
            )
            (base / "issuer.txt").write_text(key, encoding="ascii")
            initial = file_url
        if i == 2:
            monthly = url
        results.append(
            {
                "shop": "A" if c == a else "B",
                "model": mid,
                "copies": qty,
                "paid_CKB": expected,
                "fee_CKB": 0,
                "payment_hash": h,
                "payer": payment["status"],
                "designer": invoice["status"],
                "amount_debited_CKB": (before[0] - after[0]) // UNIT,
                "amount_credited_CKB": (after[1] - before[1]) // UNIT,
                "stl_sha256": digest(file.data),
                "stl_bytes": len(file.data),
                "confirmed_to_download_ms": ms,
                "unlimited": q["unlimited"],
                "before_payment_blocked": True,
                "other_shop_blocked": True,
                "signature_verified": True,
                "modified_quantity_rejected": True,
                "changed_file_detected": True,
                "redownload_without_debit": True,
            }
        )
        print(i, qty, mid, expected, "test CKB", ms, "ms", flush=True)
    final = balances_for_trial()
    assert original[0] - final[0] == final[1] - original[1] == 39 * UNIT
    studio = app.test_client()
    with studio.session_transaction() as s:
        s["designer"] = True
    page = studio.get("/studio")
    assert "39 CKB earned" in page.text
    reopened = create_app(folder)
    assert (
        shop(reopened, "example-shop-A").get(initial).data == cupdata
        and balances_for_trial() == final
    )
    report = {
        "test": "Internal demonstration, synthetic shops, real local Fiber devnet payments. No retail transactions or mainnet funds.",
        "checked_utc": datetime.now(UTC).isoformat(),
        "network": "OffCKB devnet",
        "nodes": 2,
        "interface": "Flask application routes via test clients",
        "settled_payments": len(paid),
        "jobs": len(results),
        "merchant_earnings_CKB": 39,
        "buyer_debit_CKB": 39,
        "fee_CKB": 0,
        "elapsed_seconds": round(time.monotonic() - t, 2),
        "model_download_after_app_reopen": True,
        "trial_issuer_public_key": key,
        "orders": results,
    }
    (base / "job-check.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(
        "All six jobs matched both channel balances and the designer ledger.",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "dest", type=Path, help="New private folder for the report and purchased model"
    )
    options = parser.parse_args()
    if not __debug__:
        raise SystemExit("Run without -O to enable checks.")
    dest = options.dest.resolve()
    if dest.is_relative_to(src / "static") or dest.is_relative_to(src / "templates"):
        raise SystemExit("Keep private test downloads outside the web folders.")
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=dest) as path:
        run(Path(path), dest)
