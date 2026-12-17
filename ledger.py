"""Persistent commercial terms, payment reservations, signed permits and private files."""

import base64
import calendar
import hashlib
import json
import secrets
import sqlite3
import struct
import time
import uuid
import zlib
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from collection import NEW_DESIGNS
from fiber import UNIT, Fiber

ROOT = Path(__file__).resolve().parent


def binary_size(data: bytes) -> str:
    """Read bounds of the trusted catalogue files without a full mesh allocation."""
    if len(data) != 84 + 50 * struct.unpack_from("<I", data, 80)[0]:
        raise ValueError("Unexpected catalog STL size")
    low = [float("inf")] * 3
    high = [-float("inf")] * 3
    for face in struct.iter_unpack("<12x9f2x", memoryview(data)[84:]):
        for i in range(3):
            low[i] = min(low[i], *face[i::3])
            high[i] = max(high[i], *face[i::3])
    return " × ".join(
        f"{b - a:.1f}".removesuffix(".0") for a, b in zip(low, high, strict=True)
    )


TERMS = {
    "channels": "Shop counter, online shop and marketplaces.",
    "credit": "Credit Form Studio in the product listing or on the packaging.",
    "defects": "Failed prints and unsold test pieces do not count.",
    "files": "For evaluation only. The supplied test shape is separate from the original design shown.",
}


class Problem(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class DeliveryProblem(Problem):
    """The buyer's authenticated file package can be restored."""


def canonical(obj: Any) -> bytes:
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def code() -> str:
    return uuid.uuid4().hex


def clock() -> int:
    return int(time.time())


def period(now: int) -> tuple[str, int]:
    dt = datetime.fromtimestamp(now, UTC)
    last = calendar.monthrange(dt.year, dt.month)[1]
    return dt.strftime("%Y-%m"), int(
        dt.replace(day=last, hour=23, minute=59, second=59).timestamp()
    )


def secret(path: Path, length: int) -> bytes:
    if not path.exists():
        try:
            with path.open("xb") as f:
                f.write(secrets.token_bytes(length))
        except FileExistsError:
            pass
    return path.read_bytes()


def price(model: dict, paid: int, qty: int) -> tuple[int, bool]:
    normal = qty * model["unit"]
    cap = model["cap"]
    return (
        (normal, False)
        if cap is None
        else (min(normal, max(0, cap - paid)), paid + normal >= cap)
    )


class Store:
    def __init__(self, root: Path, rail: Fiber):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.rail = rail
        self.key = Ed25519PrivateKey.from_private_bytes(
            secret(root / "designer.key", 32)
        )
        self.vault = AESGCM(secret(root / "vault.key", 32))
        self.pub = self.key.public_key().public_bytes_raw().hex()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY, data TEXT NOT NULL, published INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS periods(shop TEXT,model TEXT,month TEXT,terms TEXT, PRIMARY KEY(shop,model,month));
                CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,shop TEXT,model TEXT,month TEXT,status TEXT,
                created INTEGER,expires INTEGER,amount INTEGER,hash TEXT UNIQUE,invoice TEXT,quote TEXT,sig TEXT,
                packet BLOB,secret BLOB,fee INTEGER,issued INTEGER,permit TEXT);
                CREATE INDEX IF NOT EXISTS by_shop ON orders(shop,model,month,status);
            """)
            if not db.execute(
                "select 1 from models where id='helix-desk-cup'"
            ).fetchone():
                data = (ROOT / "fixtures" / "helix-v1.stl").read_bytes()
                asset = self.save_asset(data)
                m = {
                    "id": "helix-desk-cup",
                    "title": "Helix Desk Cup",
                    "version": "1.0-sample",
                    "designer": "Form Studio",
                    "designer_id": self.pub,
                    "unit": 2 * UNIT,
                    "cap": 30 * UNIT,
                    "terms": TERMS,
                    "hash": asset,
                    "cover": "/static/main.webp",
                    "size": len(data),
                    "dims": binary_size(data) + " mm",
                    "gallery": True,
                }
                db.execute(
                    "insert into models values(?,?,1)",
                    (
                        m["id"],
                        canonical(m).decode(),
                    ),
                )

            for model_id, title, unit, cap in NEW_DESIGNS:
                if db.execute(
                    "select 1 from models where id=?", (model_id,)
                ).fetchone():
                    continue
                data = (ROOT / "fixtures" / (model_id + ".stl")).read_bytes()
                dimensions = binary_size(data)
                listing = {
                    "id": model_id,
                    "title": title,
                    "version": "1.0-sample",
                    "designer": "Form Studio",
                    "designer_id": self.pub,
                    "unit": unit * UNIT,
                    "cap": cap * UNIT,
                    "terms": TERMS,
                    "hash": self.save_asset(data),
                    "size": len(data),
                    "dims": dimensions + " mm",
                    "cover": "/static/" + model_id + ".webp",
                    "gallery": True,
                }
                db.execute(
                    "insert or ignore into models values(?,?,1)",
                    (model_id, canonical(listing).decode()),
                )

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.root / "orders.sqlite", timeout=20)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def save_asset(self, data: bytes) -> str:
        h = digest(data)
        folder = self.root / "assets"
        folder.mkdir(exist_ok=True)
        path = folder / (h + ".stl")
        if not path.exists():
            tmp = folder / (code() + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return h

    def asset(self, h: str) -> bytes:
        try:
            b = (self.root / "assets" / (h + ".stl")).read_bytes()
        except OSError as exc:
            raise Problem(
                "The private print file is unavailable. Ask the designer to restore its backup.",
                503,
            ) from exc
        if digest(b) != h:
            raise Problem("The stored model failed its integrity check.", 503)
        return b

    def seal(self, key: bytes, aad: bytes) -> bytes:
        n = secrets.token_bytes(12)
        return n + self.vault.encrypt(n, key, aad)

    def unseal(self, blob: bytes, aad: bytes) -> bytes:
        return self.vault.decrypt(blob[:12], blob[12:], aad)

    def sign(self, obj: Any) -> str:
        return base64.b64encode(self.key.sign(canonical(obj))).decode()

    def verify(self, envelope: dict) -> bool:
        try:
            p = envelope["permit"]
            if p["issuer_key"] != self.pub or p["schema"] != "printpermit/1":
                return False
            self.key.public_key().verify(
                base64.b64decode(envelope["signature"], validate=True), canonical(p)
            )
            return True
        except (KeyError, TypeError, ValueError, InvalidSignature):
            return False

    def model(self, db, model: str, draft: bool = False) -> dict:
        row = db.execute(
            "select data,published from models where id=?", (model,)
        ).fetchone()
        if row is None or (not row["published"] and not draft):
            raise Problem("This model is unavailable.", 404)
        if draft:
            staged = db.execute(
                "select data from drafts where id=?", (model,)
            ).fetchone()
            if staged:
                return json.loads(staged[0])
        return json.loads(row["data"])

    def context(self, db, shop: str, model: str, month: str) -> tuple[dict, int]:
        m = self.model(db, model)
        frozen = db.execute(
            "select terms from periods where shop=? and model=? and month=?",
            (shop, model, month),
        ).fetchone()
        if frozen:
            m = json.loads(frozen[0])
        paid = db.execute(
            "select coalesce(sum(amount),0) from orders where shop=? and model=? and month=? and status='settled'",
            (shop, model, month),
        ).fetchone()[0]
        return m, paid

    def order(self, db, shop: str, oid: str, *, with_packet: bool = False):
        columns = (
            "*"
            if with_packet
            else (
                "id,shop,model,month,status,created,expires,amount,hash,invoice,quote,sig,secret,fee,issued,permit"
            )
        )
        row = db.execute(
            f"select {columns} from orders where id=? and shop=?", (oid, shop)
        ).fetchone()
        if not row:
            raise Problem("This purchase is unavailable in this shop.", 404)
        return row

    def quote(self, shop: str, model: str, qty: int, expected: str) -> str:
        if type(qty) is not int or not 1 <= qty <= 10000:
            raise Problem("Choose between 1 and 10,000 copies.")
        now = clock()
        month, end = period(now)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            m, paid = self.context(db, shop, model, month)
            if expected != digest(canonical([m, paid])):
                raise Problem(
                    "The listing or monthly balance changed. Reload to review the current price.",
                    409,
                )
            amount, unlimited = price(m, paid, qty)
            if amount == 0:
                prev = db.execute(
                    "select id from orders where shop=? and model=? and month=? and status='settled' and json_extract(quote,'$.unlimited')=1 order by issued desc,rowid desc limit 1",
                    (shop, model, month),
                ).fetchone()
                if prev:
                    return str(prev[0])
                raise Problem("There is no existing permit for this month.", 409)
            oid = code()
            q = {
                "order": oid,
                "buyer": shop,
                "listing": m,
                "quantity": qty,
                "month": month,
                "paid_before": paid,
                "amount": amount,
                "unlimited": unlimited,
                "through": end if unlimited else None,
                "network": self.rail.network,
                "max_fee": 0,
            }
            db.execute(
                "insert into orders(id,shop,model,month,status,created,expires,amount,quote,sig) values(?,?,?,?,'quoted',?,?,?,?,?)",
                (
                    oid,
                    shop,
                    model,
                    month,
                    now,
                    min(now + 600, end),
                    amount,
                    canonical(q).decode(),
                    self.sign(q),
                ),
            )
            return oid

    def prepare(self, shop: str, oid: str) -> None:
        with self.db() as db:
            original = self.order(db, shop, oid)
            siblings = db.execute(
                "select id from orders where shop=? and model=? and month=? and id<>? and status in ('prepared','pending','sending')",
                (shop, original["model"], original["month"], oid),
            ).fetchall()
        for sibling in siblings:
            self.reconcile(shop, sibling["id"])
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            o = self.order(db, shop, oid)
            if o["status"] != "quoted":
                return
            q = json.loads(o["quote"])
            try:
                self.key.public_key().verify(base64.b64decode(o["sig"]), canonical(q))
            except (InvalidSignature, ValueError):
                raise Problem("The saved quote signature is invalid.", 409)
            if clock() >= o["expires"]:
                db.execute("update orders set status='expired' where id=?", (oid,))
                return
            sibling = db.execute(
                "select id from orders where shop=? and model=? and month=? and status in ('prepared','sending','pending') and id<>?",
                (shop, o["model"], o["month"], oid),
            ).fetchone()
            if sibling:
                raise Problem(
                    "Another payment for this model is open. Resume it in My permits.",
                    409,
                )
            m, paid = self.context(db, shop, o["model"], o["month"])
            if m != q["listing"] or paid != q["paid_before"]:
                raise Problem(
                    "The terms or monthly balance changed. Review a fresh license.", 409
                )
            key = secrets.token_bytes(32)
            aad = canonical(q)
            packet = self.package(key, aad, m["hash"])
            db.execute(
                "update orders set status='prepared',hash=?,packet=?,secret=? where id=?",
                (digest(key), packet, self.seal(key, oid.encode()), oid),
            )

    def package(self, key: bytes, aad: bytes, model_hash: str) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(key).encrypt(
            nonce, zlib.compress(self.asset(model_hash), 3), aad
        )

    def pay(self, shop: str, oid: str) -> None:
        self.prepare(shop, oid)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            o = self.order(db, shop, oid)
            if o["status"] == "prepared":
                ttl = o["expires"] - clock()
                if ttl < 1:
                    db.execute(
                        "update orders set status='expired',secret=NULL where id=?",
                        (oid,),
                    )
                    return
                key = self.unseal(o["secret"], oid.encode())
                invoice = self.rail.create(key, o["amount"], ttl, oid)
                db.execute(
                    "update orders set status='sending',invoice=?,secret=NULL where id=?",
                    (invoice, oid),
                )
        self.reconcile(shop, oid, allow_send=True)

    def reconcile(self, shop: str, oid: str, allow_send: bool = False) -> None:
        if not allow_send:
            with self.db() as db:
                observed = self.order(db, shop, oid)
            if observed["status"] in ("settled", "expired", "failed") or (
                observed["status"] in ("quoted", "prepared")
                and clock() < observed["expires"]
            ):
                return
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            o = self.order(db, shop, oid)
            status = o["status"]
            if status in ("quoted", "prepared") and clock() >= o["expires"]:
                db.execute(
                    "update orders set status='expired',secret=NULL where id=?", (oid,)
                )
                return
            if status not in ("pending", "sending"):
                return
            result, key, fee = self.rail.read(o["hash"], o["amount"])
            if result == "unsent" and status == "sending":
                if clock() >= o["expires"]:
                    db.execute("update orders set status='expired' where id=?", (oid,))
                    return
                if allow_send:
                    self.rail.send(o["invoice"])
                    result, key, fee = self.rail.read(o["hash"], o["amount"])
            if result == "settled" and key:
                q = json.loads(o["quote"])
                if digest(key) != o["hash"] or fee > q["max_fee"]:
                    raise Problem("The settlement does not match this quote.", 409)
                now = clock()
                permit = {
                    "schema": "printpermit/1",
                    "issuer_key": self.pub,
                    "issued": now,
                    "agreement": q,
                    "payment_hash": o["hash"],
                    "fee": fee,
                }
                signed = {"permit": permit, "signature": self.sign(permit)}
                db.execute(
                    "insert or ignore into periods values(?,?,?,?)",
                    (shop, o["model"], o["month"], canonical(q["listing"]).decode()),
                )
                db.execute(
                    "update orders set status='settled',issued=?,fee=?,secret=?,permit=? where id=?",
                    (
                        now,
                        fee,
                        self.seal(key, oid.encode()),
                        canonical(signed).decode(),
                        oid,
                    ),
                )
            elif result in ("failed", "expired"):
                db.execute("update orders set status=? where id=?", (result, oid))
            elif result == "pending":
                db.execute("update orders set status='pending' where id=?", (oid,))

    def download(self, shop: str, oid: str, repair: bool = False) -> bytes:
        with self.db() as db:
            o = self.order(db, shop, oid, with_packet=True)
            if o["status"] != "settled":
                raise Problem("Complete payment to download the model.", 403)
            envelope = json.loads(o["permit"])
            if not self.verify(envelope):
                raise Problem("The permit signature is invalid.", 409)
            q = envelope["permit"]["agreement"]
            aad = canonical(q)
            try:
                key = self.unseal(o["secret"], oid.encode())
            except (InvalidTag, TypeError, ValueError):
                if not repair:
                    raise DeliveryProblem(
                        "Restore the file key from the settled payment.", 409
                    )
                result, recovered, fee = self.rail.read(
                    envelope["permit"]["payment_hash"], q["amount"]
                )
                if (
                    result != "settled"
                    or recovered is None
                    or digest(recovered) != envelope["permit"]["payment_hash"]
                    or fee != envelope["permit"]["fee"]
                ):
                    raise Problem(
                        "The nodes could not yet confirm the original payment. Try recovery again.",
                        503,
                    )
                key = recovered
                db.execute(
                    "update orders set secret=? where id=?",
                    (self.seal(key, oid.encode()), oid),
                )
            packet = o["packet"]
            if repair:
                packet = self.package(key, aad, q["listing"]["hash"])
                db.execute("update orders set packet=? where id=?", (packet, oid))
            try:
                data = zlib.decompress(
                    AESGCM(key).decrypt(packet[:12], packet[12:], aad)
                )
            except (InvalidTag, TypeError, ValueError, zlib.error):
                raise DeliveryProblem(
                    "The download failed its integrity check. Restore the package from your purchase.",
                    409,
                )
            if digest(data) != q["listing"]["hash"]:
                raise DeliveryProblem(
                    "The file differs from the signed model digest.", 409
                )
            return data
