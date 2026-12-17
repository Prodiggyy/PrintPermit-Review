"""Deterministic fault injection. These tests do not issue Fiber payments."""

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ledger
from fiber import UNIT, Fiber, NodeUnavailable, RpcRejected
from ledger import Problem, Store, canonical, digest, period


class TestRail(Fiber):
    __test__ = False
    network = "Simulation · test only"

    def __init__(self):
        self.invoices = {}
        self.states = {}
        self.debits = []
        self.offline = False
        self.liquid = True
        self.interrupt = False
        self.hold = False

    def create(self, key, amount, ttl, order):
        if self.offline:
            raise NodeUnavailable("disconnected")
        if not self.liquid:
            raise RpcRejected("insufficient liquidity")
        h = digest(key)
        self.invoices[h] = (key, amount)
        self.states.setdefault(h, "unsent")
        return h

    def send(self, invoice):
        if self.offline:
            raise NodeUnavailable("disconnected")
        assert self.states[invoice] == "unsent"
        self.debits.append(self.invoices[invoice][1])
        self.states[invoice] = "pending" if self.hold else "settled"
        if self.interrupt:
            self.interrupt = False
            raise NodeUnavailable("response lost after debit")

    def read(self, h, amount):
        if self.offline:
            raise NodeUnavailable("disconnected")
        assert self.invoices[h][1] == amount
        return (
            self.states[h],
            self.invoices[h][0] if self.states[h] == "settled" else None,
            0,
        )


@pytest.fixture
def setup(tmp_path, monkeypatch):
    now = [1796083200]  # 1 December 2026 UTC
    monkeypatch.setattr(ledger, "clock", lambda: now[0])
    rail = TestRail()
    s = Store(tmp_path, rail)
    return s, rail, now


def quote(s, qty=3, shop="shop-1"):
    with s.db() as db:
        m, paid = s.context(db, shop, "helix-desk-cup", period(ledger.clock())[0])
    return s.quote(shop, m["id"], qty, digest(canonical([m, paid])))


def row(s, oid, shop="shop-1"):
    with s.db() as db:
        return dict(s.order(db, shop, oid))


def test_first_order_and_tamper(setup):
    s, rail, _ = setup
    oid = quote(s)
    with pytest.raises(Problem):
        s.download("shop-1", oid)
    s.pay("shop-1", oid)
    o = row(s, oid)
    signed = json.loads(o["permit"])
    assert rail.debits == [6 * UNIT] and signed["permit"]["agreement"]["quantity"] == 3
    assert s.verify(signed)
    signed["permit"]["agreement"]["quantity"] = 800
    assert not s.verify(signed)
    assert (
        digest(s.download("shop-1", oid)) == json.loads(o["quote"])["listing"]["hash"]
    )


def test_28_to_cap_and_reuse(setup):
    s, rail, _ = setup
    a = quote(s, 14)
    s.pay("shop-1", a)
    b = quote(s, 3)
    s.pay("shop-1", b)
    assert rail.debits == [28 * UNIT, 2 * UNIT]
    q = json.loads(row(s, b)["quote"])
    assert q["unlimited"] and q["through"] == period(ledger.clock())[1]
    assert quote(s, 200) == b
    assert not json.loads(row(s, a)["quote"])["unlimited"]
    assert len(rail.invoices) == 2


def test_concurrent_tabs_and_duplicate_confirm(setup):
    s, rail, _ = setup
    a = quote(s, 14)
    s.pay("shop-1", a)
    orders = [quote(s, 3), quote(s, 3)]
    barrier = threading.Barrier(2)

    def buy(oid):
        barrier.wait()
        try:
            s.pay("shop-1", oid)
            return True
        except Problem:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(buy, orders)) == 1
    settled = next(o for o in orders if row(s, o)["status"] == "settled")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda _: s.pay("shop-1", settled), range(3)))
    assert sum(rail.debits) == 30 * UNIT


def test_expiry_releases_abandoned_reservation(setup):
    s, rail, now = setup
    a = quote(s)
    s.prepare("shop-1", a)
    now[0] += 610
    b = quote(s)
    s.pay("shop-1", b)
    assert row(s, a)["status"] == "expired" and len(rail.debits) == 1


def test_expired_invoice_never_sent_releases_next_purchase(setup, monkeypatch):
    s, rail, now = setup
    a = quote(s)

    def offline_before_send(invoice):
        raise NodeUnavailable("offline before send")

    with monkeypatch.context() as patch:
        patch.setattr(rail, "send", offline_before_send)
        with pytest.raises(NodeUnavailable):
            s.pay("shop-1", a)
    assert row(s, a)["status"] == "sending"
    now[0] += 610
    s.pay("shop-1", quote(s))
    assert row(s, a)["status"] == "expired"
    assert rail.debits == [6 * UNIT]


def test_pending_across_expiry_waits_for_both_nodes(setup):
    s, rail, now = setup
    a = quote(s)
    rail.hold = True
    s.pay("shop-1", a)
    now[0] += 610
    s.pay("shop-1", a)
    assert row(s, a)["status"] == "pending"
    rail.states[row(s, a)["hash"]] = "settled"
    s.reconcile("shop-1", a)
    assert row(s, a)["status"] == "settled" and rail.debits == [6 * UNIT]


def test_restore_file_key_from_original_payment(setup):
    s, rail, _ = setup
    a = quote(s)
    s.pay("shop-1", a)
    original = s.download("shop-1", a)
    with s.db() as db:
        db.execute("update orders set secret=NULL,packet=NULL where id=?", (a,))
    with pytest.raises(ledger.DeliveryProblem):
        s.download("shop-1", a)
    rail.offline = True
    with pytest.raises(NodeUnavailable):
        s.download("shop-1", a, repair=True)
    rail.offline = False
    assert s.download("shop-1", a, repair=True) == original == s.download("shop-1", a)
    assert rail.debits == [6 * UNIT]


def test_hosted_buyer_returns_to_listing_and_signs_out(setup, monkeypatch):
    from app import create_app

    s, rail, _ = setup
    monkeypatch.setenv("PP_HOST", "review.example")
    monkeypatch.setenv("PP_SHOP_ACCESS", "test-" * 7)
    client = create_app(s.root, rail).test_client()
    base = "https://review.example"
    client.get("/m/arc-card-rest", base_url=base)

    def csrf():
        with client.session_transaction(base_url=base) as state:
            return state["csrf"]

    with s.db() as db:
        model = s.model(db, "arc-card-rest")
    form = {
        "_csrf": csrf(),
        "model": model["id"],
        "quantity": "7",
        "stamp": digest(canonical([model, 0])),
    }
    assert client.post("/quotes", data=form, base_url=base).location == "/shop/login"
    resumed = client.post(
        "/shop/login", data={"access": "test-" * 7, "_csrf": csrf()}, base_url=base
    )
    assert resumed.location == "/m/arc-card-rest?copies=7"
    html = client.get(resumed.location, base_url=base).get_data(as_text=True)
    assert 'name="quantity" value="7"' in html and "7 physical copies" in html
    form["_csrf"] = csrf()
    go = client.post("/quotes", data=form, base_url=base)
    assert go.status_code == 303
    assert not rail.debits
    paid = client.post(go.location + "/pay", data={"_csrf": csrf()}, base_url=base)
    assert paid.status_code == 303 and rail.debits == [7 * UNIT]
    client.post("/shop/logout", data={"_csrf": csrf()}, base_url=base)
    assert client.get(go.location + "/stl", base_url=base).status_code == 404


def test_uncertain_payment_resumes_after_restart(setup):
    s, rail, _ = setup
    a = quote(s)
    rail.interrupt = True
    with pytest.raises(NodeUnavailable):
        s.pay("shop-1", a)
    assert row(s, a)["status"] == "sending"
    restarted = Store(s.root, rail)
    restarted.reconcile("shop-1", a)
    restarted.pay("shop-1", a)
    assert len(rail.debits) == 1 and row(restarted, a)["status"] == "settled"


def test_corrupt_package_recovers_without_payment(setup):
    s, rail, _ = setup
    a = quote(s)
    s.pay("shop-1", a)
    original = s.download("shop-1", a)
    with s.db() as db:
        db.execute("update orders set packet=? where id=?", (b"damaged", a))
    with pytest.raises(Problem, match="integrity"):
        s.download("shop-1", a)
    assert s.download("shop-1", a, repair=True) == original
    assert rail.debits == [6 * UNIT]


def test_disconnected_node_then_insufficient_liquidity(setup):
    s, rail, _ = setup
    a = quote(s)
    rail.offline = True
    with pytest.raises(NodeUnavailable):
        s.pay("shop-1", a)
    assert not rail.debits
    rail.offline = False
    rail.liquid = False
    with pytest.raises(RpcRejected):
        s.pay("shop-1", a)
    rail.liquid = True
    s.pay("shop-1", a)
    assert len(rail.debits) == 1


def test_failed_and_pending_state(setup):
    s, rail, _ = setup
    a = quote(s)
    rail.hold = True
    s.pay("shop-1", a)
    assert row(s, a)["status"] == "pending"
    b = quote(s)
    with pytest.raises(Problem, match="Another payment"):
        s.pay("shop-1", b)
    rail.states[row(s, a)["hash"]] = "failed"
    s.reconcile("shop-1", a)
    assert row(s, a)["status"] == "failed"
    with pytest.raises(Problem):
        s.download("shop-1", a)


def test_price_changes_frozen_terms_and_utc_month(setup):
    s, rail, now = setup
    a = quote(s)

    def edit_price(unit):
        with s.db() as db:
            m = s.model(db, "helix-desk-cup")
            m["unit"] = unit
            db.execute(
                "update models set data=? where id=?", (canonical(m).decode(), m["id"])
            )

    edit_price(3 * UNIT)
    with pytest.raises(Problem, match="changed"):
        s.pay("shop-1", a)
    b = quote(s, 2)
    s.pay("shop-1", b)
    edit_price(7 * UNIT)
    c = quote(s, 1)
    s.pay("shop-1", c)
    stored = row(s, b)["permit"]
    now[0] = period(now[0])[1] + 1
    assert len(rail.debits) == 2 and row(s, b)["permit"] == stored
    d = quote(s, 1)
    s.pay("shop-1", d)
    assert rail.debits == [6 * UNIT, 3 * UNIT, 7 * UNIT]


def test_shop_scope_and_cap_disabled(setup):
    s, rail, _ = setup
    a = quote(s, 15)
    s.pay("shop-1", a)
    with pytest.raises(Problem):
        s.download("shop-2", a)
    with s.db() as db:
        m = s.model(db, "helix-desk-cup")
        m["cap"] = None
        db.execute(
            "update models set data=? where id=?", (canonical(m).decode(), m["id"])
        )
    b = quote(s, 40, "shop-2")
    s.pay("shop-2", b)
    assert (
        rail.debits[-1] == 80 * UNIT
        and not json.loads(row(s, b, "shop-2")["quote"])["unlimited"]
    )


def test_tampered_quote_signature(setup):
    s, rail, _ = setup
    a = quote(s)
    with s.db() as db:
        db.execute("update orders set sig='AAAA' where id=?", (a,))
    with pytest.raises(Problem, match="signature"):
        s.pay("shop-1", a)
    assert not rail.debits


def test_catalog_draft_publish_and_restart(setup):
    from app import create_app

    s, rail, _ = setup
    app = create_app(s.root, rail)
    studio = app.test_client()
    buyer = app.test_client()
    page = buyer.get("/models").get_data(as_text=True)
    assert page.count('class="object-link"') == 4
    assert all(title in page for _, title, _, _ in ledger.NEW_DESIGNS)
    with studio.session_transaction() as session:
        session.update(designer=True, csrf="studio-token")
    fields = {
        "_csrf": "studio-token",
        "title": "Rill Pocket Tray",
        "version": "1.1",
        "unit": "3",
        "capped": "on",
        "cap": "24",
        "description": "A tray for the keys you reach for every morning.",
        "cover_alt": "An olive tray with a raised rim on a pale shelf.",
        **ledger.TERMS,
    }
    url = "/studio/model/rill-pocket-tray"
    draft = studio.post(url, data={**fields, "action": "draft"}, follow_redirects=True)
    assert draft.status_code == 200 and fields["description"] in draft.get_data(
        as_text=True
    )
    assert fields["description"] not in buyer.get("/models").get_data(as_text=True)
    assert studio.post(url, data={**fields, "action": "publish"}).status_code == 303
    restarted = create_app(s.root, rail).test_client()
    for path in ("/models", "/m/rill-pocket-tray"):
        body = restarted.get(path).get_data(as_text=True)
        assert fields["description"] in body and fields["cover_alt"] in body
    assert (
        restarted.get("/models").get_data(as_text=True).count('class="object-link"')
        == 4
    )


def test_http_auth_csrf_and_invalid_upload(setup):
    import io

    from app import create_app

    s, rail, _ = setup
    app = create_app(s.root, rail)
    client = app.test_client()
    assert client.get("/studio").status_code == 302
    assert client.post("/quotes", json={}).status_code == 403
    client.get("/")
    with client.session_transaction() as sess:
        token = sess["csrf"]
    assert (
        client.post(
            "/studio/login", data={"access": "wrong", "_csrf": token}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/studio/login",
            data={
                "access": (s.root / "studio.access").read_bytes().hex(),
                "_csrf": token,
            },
        ).status_code
        == 303
    )
    with client.session_transaction() as sess:
        token = sess["csrf"]
    f = {
        "title": "Incomplete",
        "version": "1",
        "unit": "1",
        "_csrf": token,
        **ledger.TERMS,
        "stl": (io.BytesIO(b"not a mesh"), "bad.stl"),
    }
    assert client.post("/studio/model", data=f).status_code == 400
    for path in (
        "/static/helix-v1.stl",
        "/models/helix-v1.stl",
        "/tools/make_model.py",
        "/.private/studio.access",
    ):
        assert client.get(path).status_code == 404
