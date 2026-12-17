"""Exercise the public experience without using a live payment channel."""

import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_ledger import TestRail, quote

from cloud.launch import web_app
from collection import FEATURES


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("PP_SHOP_ACCESS", "buyer-code-" * 3)
    monkeypatch.setenv("PP_STUDIO_ACCESS", "studio-code-" * 3)
    monkeypatch.setenv("PP_HOST", "shop.example")
    app = web_app(tmp_path, media=tmp_path)
    app.config.update(
        TESTING=True, SERVER_NAME="shop.example", PREFERRED_URL_SCHEME="https"
    )
    return app.test_client(), app.extensions["ledger"]


def test_estimates_use_exact_royalties_and_create_no_order(site):
    client, store = site
    page = client.get("/review/helix-desk-cup?copies=3").text
    assert "28 of 30 CKB" in page and "You save 4 CKB" in page
    for price in (6, 2, 0):
        assert f"<strong>{price} <span>CKB" in page
    assert "No new payment" in page
    assert 'id="pay"' not in page
    assert client.get("/review/helix-desk-cup?copies=10001").status_code == 400
    with store.db() as db:
        assert db.execute("select count(*) from orders").fetchone()[0] == 0


def test_metadata_only_for_public_pages(site):
    client, _ = site
    for key in [*FEATURES, "demo"]:
        path = f"/m/{key}" if key != "demo" else "/demo/"
        body = client.get(path + "?copies=15&extra=private").text
        assert f"https://shop.example/static/share-{key}.jpg" in body
        assert "extra=private" not in body
        assert client.get(f"/static/share-{key}.jpg").mimetype == "image/jpeg"
    for path in ["/verify", "/shop/login", "/studio/login", "/?preview=1"]:
        assert 'property="og:' not in client.get(path).text


def test_video_and_sanitized_recording(site):
    client, _ = site
    assert client.get("/demo/").text.count("data-time=") == 6
    rows = client.get("/static/recorded-orders.json").json
    assert [r["royalty_CKB"] for r in rows] == [6, 22, 2]
    for row in rows:
        assert row["payer"] == "Success" and row["designer"] == "Paid"
        assert set(row) <= {
            "network",
            "royalty_CKB",
            "fee_CKB",
            "payment_hash",
            "payer",
            "designer",
            "downloaded",
            "sha256",
            "size",
        }


def test_only_verified_permit_offers_file_matching(site):
    client, store = site
    store.rail = TestRail()
    oid = quote(store)
    store.pay("shop-1", oid)
    with store.db() as db:
        signed = json.loads(store.order(db, "shop-1", oid)["permit"])
    client.get("/verify")
    with client.session_transaction() as state:
        csrf = state["csrf"]

    def verify():
        data = io.BytesIO(json.dumps(signed).encode())
        return client.post(
            "/verify", data={"permit": (data, "s.json"), "_csrf": csrf}
        ).text

    expected = signed["permit"]["agreement"]["listing"]["hash"]
    assert f'data-digest="{expected}"' in verify()
    signed["permit"]["agreement"]["quantity"] += 1
    assert "data-digest" not in verify()


def test_trial_is_independent_and_reconciles(site):
    client, store = site
    report = client.get("/static/trial.json").json
    assert report["trial_issuer_public_key"] != store.pub
    rows = report["orders"]
    assert [(o["shop"], o["paid_CKB"]) for o in rows] == [
        ("A", 6),
        ("A", 22),
        ("A", 2),
        ("A", 0),
        ("B", 6),
        ("A", 3),
    ]
    paid = [o for o in rows if o["paid_CKB"]]
    assert len({o["payment_hash"] for o in paid}) == report["settled_payments"] == 5
    assert rows[3]["reused_monthly_permit"]
    assert sum(o["amount_debited_CKB"] for o in paid) == report["buyer_debit_CKB"] == 39
    assert (
        sum(o["amount_credited_CKB"] for o in paid)
        == report["merchant_earnings_CKB"]
        == 39
    )
    assert all(o["payer"] == "Success" and o["designer"] == "Paid" for o in paid)
    assert report["slicing"]["model_sha256"] == rows[0]["stl_sha256"]
    assert report["slicing"]["physical_print"] is False


def test_sample_signature_matches_test_issuer(site):
    import base64

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    from ledger import canonical

    client, _ = site
    report = client.get("/static/trial.json").json
    data = client.get("/static/example-permit.json").json
    key = report["trial_issuer_public_key"]
    assert key in client.get("/static/sample.js").text
    verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))
    permit = data["permit"]
    signature = base64.b64decode(data["signature"], validate=True)
    assert permit["payment_hash"] == report["orders"][0]["payment_hash"]
    assert permit["agreement"]["buyer"] == "example-shop-A"
    assert permit["agreement"]["listing"]["hash"] == report["slicing"]["model_sha256"]
    verifier.verify(signature, canonical(permit))
    permit["agreement"]["quantity"] = 4
    with pytest.raises(InvalidSignature):
        verifier.verify(signature, canonical(permit))
