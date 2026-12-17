"""Exercise live catalogue purchases from a new browser shop on the local devnet."""

import argparse
import base64
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fiber import BUYER, SELLER, UNIT, rpc
from ledger import canonical


def balance(port, peer):
    channels = rpc(port, "list_channels", {})["channels"]
    return sum(
        int(c["local_balance"], 16)
        for c in channels
        if c["pubkey"] == peer and c["state"]["state_name"] == "ChannelReady"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    assert urlsplit(args.url).hostname in ("localhost", "127.0.0.1")
    dest = args.out
    dest.mkdir(parents=True, exist_ok=True)
    buyer_node = rpc(BUYER, "node_info")
    seller_node = rpc(SELLER, "node_info")
    assert buyer_node["pubkey"] != seller_node["pubkey"]
    assert (
        buyer_node["chain_hash"]
        == seller_node["chain_hash"]
        == "0xd4cef48181d67b02e518b4628aa094f6f48396e2b417d78fbe652a2e816bbf3d"
    )

    def balances():
        return {
            "buyer": balance(BUYER, seller_node["pubkey"]),
            "seller": balance(SELLER, buyer_node["pubkey"]),
        }

    before = balances()
    orders = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        shop = b.new_context(viewport={"width": 1366, "height": 768})
        page = shop.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        issuer = shop.request.get(args.url + "/issuer.json").json()["public_key"]
        verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(issuer))
        other = b.new_context()
        cases = [
            ("Rill Pocket Tray", "rill-pocket-tray", 3, 6, False),
            ("Arc Card Rest", "arc-card-rest", 3, 3, False),
            ("Pleat Stem Vase", "pleat-stem-vase", 3, 9, False),
            ("Helix Desk Cup", "helix-desk-cup", 3, 6, False),
            ("Arc Card Rest", "arc-card-rest", 12, 9, True),
        ]
        for i, (title, mid, qty, charge, unlimited) in enumerate(cases):
            page.goto(args.url + "/models")
            page.locator(f'.object-link[href="/m/{mid}"]').click()
            expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
            page.locator("#copies").fill(str(qty))
            expect(page.locator("#total")).to_have_text(f"{charge} CKB")
            page.locator("#review").click()
            expect(page.locator("#pay")).to_contain_text(f"Pay {charge} CKB")
            oid = page.url.rsplit("/", 1)[-1]
            if i == 0:
                page.screenshot(path=dest / "tray-checkout.png")
            page.locator("#pay").click()
            expect(page.get_by_role("heading", name="License ready")).to_be_visible(
                timeout=30000
            )
            if i == 0:
                page.screenshot(path=dest / "tray-settled.png")
            with page.expect_download() as f:
                page.get_by_role("link", name="Download STL").click()
            raw = Path(f.value.path()).read_bytes()
            master = (
                ROOT
                / "fixtures"
                / ("helix-v1.stl" if mid == "helix-desk-cup" else mid + ".stl")
            )
            expected = hashlib.sha256(master.read_bytes()).hexdigest()
            assert hashlib.sha256(raw).hexdigest() == expected
            signed = shop.request.get(f"{args.url}/permits/{oid}/signed.json").json()
            permit = signed["permit"]
            verifier.verify(base64.b64decode(signed["signature"]), canonical(permit))
            q = permit["agreement"]
            assert (
                q["listing"]["id"],
                q["listing"]["hash"],
                q["amount"],
                q["quantity"],
                q["unlimited"],
            ) == (mid, expected, charge * UNIT, qty, unlimited)
            payment_hash = permit["payment_hash"]
            lookup = {"payment_hash": "0x" + payment_hash}
            payer = rpc(BUYER, "get_payment", lookup)
            payee = rpc(SELLER, "get_invoice", lookup)
            assert payer["status"] == "Success" and payee["status"] == "Paid"
            assert (
                int(payee["invoice"]["amount"], 16) == charge * UNIT
                and int(payer["fee"], 16) == 0
            )
            assert (
                hashlib.sha256(bytes.fromhex(payer["payment_preimage"][2:])).hexdigest()
                == payment_hash
            )
            assert other.request.get(f"{args.url}/orders/{oid}/stl").status == 404
            page.reload()
            expect(page.get_by_role("heading", name="License ready")).to_be_visible()
            page.get_by_role("link", name="View permit").click()
            page.get_by_role("link", name="Verify this permit").click()
            expect(page.get_by_text("Signature verified")).to_be_visible()
            orders.append(
                {
                    "model": mid,
                    "order": oid,
                    "requested_copies": qty,
                    "royalty_CKB": charge,
                    "unlimited": unlimited,
                    "payment_hash": payment_hash,
                    "buyer_status": "Success",
                    "seller_status": "Paid",
                    "fee_shannons": 0,
                    "preimage_commitment_verified": True,
                    "download_matches_master_sha256": expected,
                    "signature_verified": True,
                    "other_shop_download_denied": True,
                }
            )
        page.goto(args.url + "/m/arc-card-rest")
        expect(page.locator("#review")).to_contain_text("View monthly permit")
        page.locator("#review").click()
        expect(page).to_have_url(args.url + "/orders/" + orders[-1]["order"])
        page.goto(args.url + "/permits")
        expect(page.locator(".order-row")).to_have_count(len(orders))
        assert not errors
        b.close()
    after = balances()
    total = sum(o["royalty_CKB"] for o in orders)
    assert (
        before["buyer"] - after["buyer"]
        == after["seller"] - before["seller"]
        == total * UNIT
    )
    evidence = {
        "checked_at_utc": datetime.now(UTC).isoformat(),
        "network": "isolated CKB devnet",
        "chain": buyer_node["chain_hash"],
        "buyer_node": buyer_node["pubkey"],
        "seller_node": seller_node["pubkey"],
        "issuer_public_key": issuer,
        "before_shannons": before,
        "after_shannons": after,
        "orders": orders,
        "total_paid_CKB": total,
        "monthly_permit_reused": True,
        "purchase_history_count": len(orders),
        "browser_errors": errors,
    }
    (dest / "payments.json").write_text(json.dumps(evidence, indent=2))
    print(
        f"{len(orders)} live settlements verified for four models, {total} devnet CKB, zero routing fees. All file digests and signatures match."
    )


if __name__ == "__main__":
    main()
