"""Publish a model, buy it without JavaScript, then exercise recovery on the isolated QA store."""

import argparse
import hashlib
import json
import sqlite3
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fiber import BUYER, SELLER, rpc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("qa_store", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    assert (
        urlsplit(args.url).hostname == "127.0.0.1" and args.qa_store.name == "robust-qa"
    )
    args.out.mkdir(exist_ok=True, parents=True)
    title = "Studio proof " + uuid.uuid4().hex[:7]
    expected = hashlib.sha256(
        (ROOT / "fixtures/arc-card-rest.stl").read_bytes()
    ).hexdigest()

    def balances():
        return [
            sum(
                int(c["local_balance"], 16)
                for c in rpc(port, "list_channels", {})["channels"]
                if c["state"]["state_name"] == "ChannelReady"
                and c["pubkey"] == rpc(peer, "node_info")["pubkey"]
            )
            for port, peer in ((BUYER, SELLER), (SELLER, BUYER))
        ]

    before = balances()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        studio = browser.new_page()
        buyer = browser.new_context(java_script_enabled=False).new_page()
        studio.goto(args.url + "/studio")
        studio.locator("[name=access]").fill(
            (args.qa_store / "studio.access").read_bytes().hex()
        )
        studio.get_by_role("button", name="Sign in").click()
        studio.get_by_role("link", name="New model").click()
        studio.locator("[name=title]").fill(title)
        studio.locator("[name=unit]").fill("0.75")
        studio.locator("[name=cap]").fill("9")
        studio.locator("[name=description]").fill("An arched rest for a place card.")
        studio.locator("[name=cover_alt]").fill(
            "A blue card rest viewed from the front."
        )
        studio.locator("[name=stl]").set_input_files(ROOT / "fixtures/arc-card-rest.stl")
        studio.locator("[name=cover]").set_input_files(
            ROOT / "static/arc-card-rest.webp"
        )
        studio.locator("[value=draft]").click()
        buyer.goto(args.url + "/models")
        expect(buyer.get_by_text(title)).to_have_count(0)
        studio.get_by_role("link", name="Edit and publish").click()
        studio.locator("[value=publish]").click()
        listing = studio.url
        buyer.goto(listing)
        expect(
            buyer.get_by_alt_text("A blue card rest viewed from the front.")
        ).to_be_visible()
        buyer.locator("#copies").fill("1")
        buyer.locator("#review").click()
        expect(buyer.locator("#pay")).to_contain_text("Pay 0.75 CKB")
        order_url = buyer.url
        buyer.locator("#pay").click()
        for _ in range(15):
            if buyer.get_by_role("heading", name="License ready").count():
                break
            buyer.wait_for_timeout(350)
            buyer.reload()
        expect(buyer.get_by_role("heading", name="License ready")).to_be_visible()
        oid = order_url.rsplit("/", 1)[-1]
        signed = buyer.request.get(f"{args.url}/permits/{oid}/signed.json").json()[
            "permit"
        ]
        q = signed["agreement"]
        assert q["listing"]["title"] == title and q["listing"]["hash"] == expected
        payment = {"payment_hash": "0x" + signed["payment_hash"]}
        assert rpc(BUYER, "get_payment", payment)["status"] == "Success"
        assert rpc(SELLER, "get_invoice", payment)["status"] == "Paid"
        settled = balances()
        assert before[0] - settled[0] == settled[1] - before[1] == 75000000
        # Damage only the purchase created above, in the named QA store.
        with sqlite3.connect(args.qa_store / "orders.sqlite") as db:
            changed = db.execute(
                "update orders set packet=NULL,secret=NULL where id=? and hash=? and status='settled' and shop=?",
                (oid, signed["payment_hash"], q["buyer"]),
            ).rowcount
            assert changed == 1
        buyer.get_by_role("link", name="Download STL").click()
        expect(
            buyer.get_by_role("heading", name="Restore your download")
        ).to_be_visible()
        buyer.screenshot(path=args.out / "restore.png")
        with buyer.expect_download() as download:
            buyer.get_by_role("button", name="Restore STL").click()
        assert (
            hashlib.sha256(Path(download.value.path()).read_bytes()).hexdigest()
            == expected
        )
        assert balances() == settled
        buyer.goto(args.url + "/permits")
        expect(buyer.get_by_text(title, exact=True)).to_be_visible()
        studio.goto(args.url + "/studio")
        expect(studio.locator(".sale").filter(has_text=title)).to_contain_text(
            "0.75 CKB"
        )
        browser.close()
    proof = {
        "published_model": title,
        "purchase_hash": signed["payment_hash"],
        "royalty_shannons": 75000000,
        "buyer": "Success",
        "seller": "Paid",
        "lowered_buyer_and_increased_seller_balances": True,
        "checkout_without_javascript": True,
        "draft_hidden": True,
        "restored_from_original_payment": True,
        "extra_debit_for_restore": False,
        "verified_stl_sha256": expected,
        "designer_earnings_visible": True,
    }
    (args.out / "studio-delivery.json").write_text(json.dumps(proof, indent=2))
    print(
        "PASS: private draft to published model, native checkout, 0.75 devnet CKB settled, paid file/key restored with no additional debit, studio earnings visible."
    )


if __name__ == "__main__":
    main()
