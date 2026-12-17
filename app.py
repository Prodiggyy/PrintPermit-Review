import argparse
import hmac
import io
import json
import os
import re
import secrets
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.exceptions import HTTPException

from collection import presentation
from fiber import UNIT, Fiber, NodeUnavailable, RpcRejected
from ledger import (
    ROOT,
    TERMS,
    DeliveryProblem,
    Problem,
    Store,
    canonical,
    clock,
    code,
    digest,
    period,
    price,
    secret,
)


def ckb(n: int) -> str:
    return format(Decimal(n) / UNIT, "f")


def date(n: int) -> str:
    return datetime.fromtimestamp(n, UTC).strftime("%d %b %Y").lstrip("0")


def create_app(
    data: Path | None = None,
    rail: Fiber | None = None,
    *,
    trial_access: str | None = None,
    studio_access: str | None = None,
) -> Flask:
    app = Flask(__name__)
    trial = trial_access is not None
    if trial and (data is None or not trial_access or len(trial_access) < 24):
        raise ValueError("A shop trial needs its own store and private access code.")
    root = data or Path(os.environ.get("PRINTPERMIT_DATA", str(ROOT / ".private")))
    store = Store(root, rail or Fiber())
    app.extensions["ledger"] = store
    app.secret_key = (
        secrets.token_bytes(32) if trial else secret(root / "session.key", 32)
    )
    if studio_access is not None and (trial or len(studio_access) < 24):
        raise ValueError("The hosted studio needs its own private access code.")
    designer_pass = studio_access or secret(root / "studio.access", 18).hex()
    public_mode = (
        trial
        or bool(os.getenv("PP_HOST"))
        or os.getenv("PP_BIND", "127.0.0.1") != "127.0.0.1"
    )
    if (
        public_mode
        and not trial
        and not (os.getenv("PP_HOST") and len(os.getenv("PP_SHOP_ACCESS", "")) >= 24)
    ):
        raise ValueError(
            "Set PP_HOST and a private PP_SHOP_ACCESS of at least 24 characters for a public deployment."
        )
    if public_mode and not trial:
        # Rotating either access code invalidates old sessions while preserving the shop.
        app.secret_key = hmac.digest(
            app.secret_key,
            canonical([os.environ["PP_SHOP_ACCESS"], designer_pass]),
            "sha256",
        )
    app.config["SESSION_COOKIE_SECURE"] = public_mode
    app.jinja_env.globals["public_mode"] = public_mode
    app.jinja_env.globals["shop_trial"] = trial
    app.jinja_env.globals["preview_site"] = False
    app.config.update(
        MAX_CONTENT_LENGTH=29 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME="printpermit",
        TRUSTED_HOSTS=["localhost", "127.0.0.1"]
        + ([os.environ["PP_HOST"]] if os.getenv("PP_HOST") else []),
    )
    app.jinja_env.filters.update(ckb=ckb, date=date)

    def shop():
        if "shop" not in session:
            session["shop"] = code()
        return session["shop"]

    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    app.jinja_env.globals.update(csrf=csrf, network=store.rail.network)

    def designer():
        if not session.get("designer"):
            raise Problem("Sign in to Form Studio to use designer tools.", 403)

    @app.before_request
    def protect():
        if trial:
            if request.path.startswith("/studio"):
                abort(404)
            if not session.get("buyer_authorized") and request.endpoint not in {
                "static",
                "shop_login",
                "issuer",
            }:
                if request.method != "GET" or request.path.endswith("/status"):
                    raise Problem("Sign in with your shop test code to continue.", 403)
                return redirect(url_for("shop_login"), 303)
        if request.method == "POST":
            token = request.headers.get("X-CSRF-Token") or request.form.get("_csrf", "")
            if (
                not token
                or not token.isascii()
                or not hmac.compare_digest(str(session.get("csrf", "")), token)
            ):
                raise Problem(
                    "Your session changed. Reload this page and try again.", 403
                )

    @app.after_request
    def headers(res):
        if trial:
            res.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.endpoint != "static":
            res.headers["Cache-Control"] = "private, no-store"
        return res

    @app.errorhandler(Problem)
    def issue(e):
        if request.is_json or request.path.endswith("/status"):
            return jsonify(error=str(e)), e.status
        return render_template("error.html", message=str(e)), e.status

    @app.errorhandler(HTTPException)
    def http_error(e):
        return render_template("error.html", message=e.description), e.code

    @app.errorhandler(NodeUnavailable)
    @app.errorhandler(RpcRejected)
    def payment_error(e):
        if request.is_json or request.path.endswith("/status"):
            return jsonify(error=str(e)), 503
        return render_template("error.html", message=str(e)), 503

    @app.get("/models")
    def collection():
        month, _ = period(clock())
        with store.db() as db:
            listings = []
            for row in db.execute(
                "select id from models where published=1 order by rowid"
            ):
                m, _ = store.context(db, shop(), row["id"], month)
                listings.append((m, presentation(m)))
        return render_template("collection.html", listings=listings)

    @app.get("/licensing")
    def licensing():
        return render_template("licensing.html")

    @app.get("/")
    @app.get("/m/<model>")
    def listing(model="helix-desk-cup"):
        month, end = period(clock())
        quantity = request.args.get("copies", 3, type=int)
        if not 1 <= quantity <= 10000:
            quantity = 3
        draft = request.args.get("preview") == "1"
        if draft:
            designer()
        with store.db() as db:
            m, paid = (
                (store.model(db, model, True), 0)
                if draft
                else store.context(db, shop(), model, month)
            )
        return render_template(
            "listing.html",
            m=m,
            product=presentation(m),
            paid=paid,
            end=end,
            stamp=digest(canonical([m, paid])),
            draft=draft,
            quantity=quantity,
            initial_price=price(m, paid, quantity),
        )

    @app.post("/quotes")
    def quote():
        # Public deployments show the catalogue. An operator-issued shop credential
        # is required before a public request can spend the hosted devnet balance.
        p = request.get_json() if request.is_json else request.form.to_dict()
        if (
            not isinstance(p, dict)
            or not isinstance(p.get("model"), str)
            or not isinstance(p.get("stamp"), str)
            or "quantity" not in p
        ):
            raise Problem("The purchase request is incomplete.")
        if not request.is_json:
            try:
                p["quantity"] = int(p["quantity"])
            except (TypeError, ValueError):
                raise Problem("Choose between 1 and 10,000 copies.")
        if public_mode and not session.get("buyer_authorized"):
            with store.db() as db:
                store.model(db, p["model"])
            if type(p["quantity"]) is not int or not 1 <= p["quantity"] <= 10000:
                raise Problem("Choose between 1 and 10,000 copies.")
            session["resume_listing"] = [p["model"], p["quantity"]]
            target = (
                url_for("public_review", model=p["model"], copies=p["quantity"])
                if app.jinja_env.globals.get("hosted_demo")
                else url_for("shop_login")
            )
            return jsonify(url=target) if request.is_json else redirect(target, 303)
        oid = store.quote(shop(), p["model"], p["quantity"], p["stamp"])
        target = url_for("checkout", oid=oid)
        return jsonify(url=target) if request.is_json else redirect(target, 303)

    @app.get("/orders/<oid>")
    def checkout(oid):
        message = None
        with store.db() as db:
            o = store.order(db, shop(), oid)
        if o["status"] not in ("settled", "expired", "failed"):
            try:
                store.reconcile(shop(), oid)
            except (NodeUnavailable, RpcRejected) as exc:
                message = str(exc)
            with store.db() as db:
                o = store.order(db, shop(), oid)
        return render_template(
            "checkout.html",
            o=o,
            q=json.loads(o["quote"]),
            pub=store.pub,
            message=message,
            ttl=max(0, o["expires"] - clock()),
        )

    @app.post("/orders/<oid>/pay")
    def pay(oid):
        store.pay(shop(), oid)
        if not request.is_json:
            return redirect(url_for("checkout", oid=oid), 303)
        with store.db() as db:
            return jsonify(status=store.order(db, shop(), oid)["status"])

    @app.get("/orders/<oid>/status")
    def status(oid):
        store.reconcile(shop(), oid)
        with store.db() as db:
            o = store.order(db, shop(), oid)
            return jsonify(status=o["status"])

    @app.get("/permits")
    def history():
        with store.db() as db:
            rows = db.execute(
                "select id,quote,status,created,amount from orders where shop=? and status<>'quoted' order by created desc,rowid desc",
                (shop(),),
            ).fetchall()
        return render_template(
            "history.html", orders=[(o, json.loads(o["quote"])) for o in rows]
        )

    @app.get("/orders/<oid>/stl")
    def download(oid):
        try:
            data = store.download(shop(), oid)
        except DeliveryProblem:
            return render_template("recover.html", oid=oid), 409
        with store.db() as db:
            o = store.order(db, shop(), oid)
        return send_file(
            io.BytesIO(data),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=o["model"] + ".stl",
        )

    @app.post("/orders/<oid>/restore")
    def restore(oid):
        try:
            store.download(shop(), oid, repair=True)
        except (NodeUnavailable, RpcRejected, Problem) as exc:
            return render_template("recover.html", oid=oid, message=str(exc)), 503
        return redirect(url_for("download", oid=oid), 303)

    def signed(oid):
        with store.db() as db:
            o = store.order(db, shop(), oid)
        if not o["permit"]:
            raise Problem("This permit is awaiting settlement.", 403)
        env = json.loads(o["permit"])
        if not store.verify(env):
            raise Problem("The permit signature could not be verified.", 409)
        return env

    @app.get("/permits/<oid>")
    def permit(oid):
        env = signed(oid)
        return render_template(
            "permit.html", p=env["permit"], q=env["permit"]["agreement"], oid=oid
        )

    @app.get("/permits/<oid>/signed.json")
    def signed_file(oid):
        return send_file(
            io.BytesIO(canonical(signed(oid))),
            mimetype="application/json",
            as_attachment=True,
            download_name="permit-" + oid[:8] + ".json",
        )

    @app.get("/issuer.json")
    def issuer():
        return jsonify(issuer="Form Studio", algorithm="Ed25519", public_key=store.pub)

    @app.route("/verify", methods=["GET", "POST"])
    @app.get("/v/<oid>")
    def verify(oid=None):
        result = None
        info = None
        if oid:
            with store.db() as db:
                row = db.execute(
                    "select permit from orders where id=? and status='settled'", (oid,)
                ).fetchone()
            env = json.loads(row[0]) if row else {}
            result = store.verify(env)
        elif request.method == "POST":
            try:
                raw = request.files["permit"].stream.read(32769)
                env = json.loads(raw) if len(raw) <= 32768 else {}
                result = store.verify(env)
            except (ValueError, KeyError, TypeError):
                result = False
        if result:
            q = env["permit"]["agreement"]
            info = {
                "title": q["listing"]["title"],
                "model_hash": q["listing"]["hash"],
                "version": q["listing"]["version"],
                "quantity": q["quantity"],
                "through": q["through"],
                "ended": q["through"] is not None and clock() > q["through"],
                "issued": env["permit"]["issued"],
                "network": q["network"],
            }
        return render_template("verify.html", result=result, info=info, pub=store.pub)

    @app.route("/studio/login", methods=["GET", "POST"])
    def login():
        if session.get("designer"):
            return redirect("/studio")
        if request.method == "POST":
            supplied = request.form.get("access", "").strip()
            if not hmac.compare_digest(supplied.encode(), designer_pass.encode()):
                raise Problem("The studio access code is incorrect.", 403)
            session["designer"] = True
            session["csrf"] = secrets.token_urlsafe(24)
            return redirect("/studio", 303)
        return render_template("login.html", studio=True)

    @app.route("/shop/login", methods=["GET", "POST"])
    def shop_login():
        if request.method == "POST":
            pw = trial_access if trial else os.getenv("PP_SHOP_ACCESS")
            supplied = request.form.get("access", "").strip()
            if not pw or not hmac.compare_digest(supplied.encode(), pw.encode()):
                if public_mode:
                    return render_template(
                        "login.html", studio=False, invalid=True
                    ), 403
                raise Problem("The shop access code is incorrect.", 403)
            session["buyer_authorized"] = True
            session["shop"] = digest(secret(root / "shop.identity", 32))[:32]
            session["csrf"] = secrets.token_urlsafe(24)
            if resume := session.pop("resume_listing", None):
                return redirect(
                    url_for("listing", model=resume[0], copies=resume[1]), 303
                )
            return redirect("/", 303)
        if app.jinja_env.globals.get("hosted_demo") and (
            resume := session.get("resume_listing")
        ):
            with store.db() as db:
                selected = store.model(db, resume[0])
            return render_template(
                "login.html", studio=False, selected=selected, copies=resume[1]
            )
        return render_template("login.html", studio=False)

    @app.post("/shop/logout")
    def shop_logout():
        for field in ("buyer_authorized", "shop", "resume_listing", "csrf"):
            session.pop(field, None)
        return redirect("/models", 303)

    @app.post("/studio/logout")
    def logout():
        session.pop("designer", None)
        return redirect("/", 303)

    @app.get("/studio")
    def studio():
        if not session.get("designer"):
            return redirect("/studio/login")
        with store.db() as db:
            models = [
                (json.loads(r[0]), r[1], r[2])
                for r in db.execute(
                    "select coalesce(drafts.data,models.data),published,drafts.id is not null "
                    "from models left join drafts on drafts.id=models.id order by models.rowid desc"
                )
            ]
            rows = db.execute(
                "select quote,issued,amount,id from orders where status='settled' order by issued desc"
            ).fetchall()
        return render_template(
            "studio.html",
            models=models,
            orders=[(r, json.loads(r["quote"])) for r in rows],
            earnings=sum(r["amount"] for r in rows),
        )

    @app.route("/studio/model", methods=["GET", "POST"], defaults={"model": None})
    @app.route("/studio/model/<model>", methods=["GET", "POST"])
    def edit(model):
        designer()
        with store.db() as db:
            m = store.model(db, model, True) if model else None
        if request.method == "GET":
            return render_template(
                "edit.html",
                m=m,
                product=presentation(m) if m else None,
                terms=TERMS if not m else m["terms"],
            )

        def field(name, limit):
            value = request.form.get(name, "").strip()
            if not value or len(value) > limit:
                raise Problem("Check the " + name + " field.")
            return value

        def money(name):
            try:
                x = Decimal(field(name, 20)) * UNIT
                if not x.is_finite() or x != int(x) or not 0 < x <= 1_000_000 * UNIT:
                    raise ValueError
                return int(x)
            except (InvalidOperation, ValueError, OverflowError):
                raise Problem(
                    "Enter a positive CKB amount with up to eight decimal places."
                )

        title = field("title", 100)
        mid = (
            m["id"]
            if m
            else (re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")[:48] or "model")
            + "-"
            + code()[:6]
        )
        obj = dict(
            m or {},
            id=mid,
            title=title,
            version=field("version", 24),
            unit=money("unit"),
            cap=money("cap") if "capped" in request.form else None,
            designer="Form Studio",
            designer_id=store.pub,
            terms={k: field(k, 500) for k in TERMS},
        )
        stl = request.files.get("stl")
        cover = request.files.get("cover")
        for key, limit in (("description", 300), ("cover_alt", 240)):
            if key in request.form:
                value = request.form[key].strip()
                if len(value) > limit:
                    raise Problem(
                        "Shorten the product description or image description."
                    )
                obj[key] = value
        if stl and stl.filename:
            b = stl.stream.read(24 * 1024 * 1024 + 1)
            if len(b) > 24 * 1024 * 1024 or not stl.filename.lower().endswith(".stl"):
                raise Problem("Choose an STL smaller than 24 MB.")
            try:
                import numpy as np
                import trimesh

                mesh = trimesh.load_mesh(io.BytesIO(b), file_type="stl")
                if (
                    not 4 <= len(mesh.faces) <= 500000
                    or not mesh.is_volume
                    or not np.all(np.isfinite(mesh.vertices))
                    or np.any(mesh.extents > 2000)
                ):
                    raise ValueError
            except (
                ValueError,
                TypeError,
                IndexError,
                OverflowError,
                OSError,
                RuntimeError,
            ):
                raise Problem(
                    "The STL must be a closed, outward-facing 3D solid in millimetres."
                )
            obj.update(
                hash=store.save_asset(b),
                dims=" × ".join(f"{x:.1f}" for x in mesh.extents) + " mm",
                size=len(b),
                gallery=False,
            )
        elif not m:
            raise Problem("Choose a printable STL.")
        if cover and cover.filename:
            try:
                im = Image.open(cover.stream)
                if (
                    im.format not in ("PNG", "JPEG", "WEBP")
                    or im.width * im.height > 16_000_000
                    or min(im.size) < 128
                ):
                    raise ValueError
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((1600, 1600))
                folder = root / "covers"
                folder.mkdir(exist_ok=True)
                cid = code()
                im.save(folder / (cid + ".webp"), quality=90)
                obj.update(cover="/covers/" + cid, gallery=False)
            except (
                OSError,
                ValueError,
                UnidentifiedImageError,
                Image.DecompressionBombError,
            ):
                raise Problem(
                    "Choose a JPG, PNG or WebP cover between 128 pixels and 16 megapixels."
                )
        elif not m:
            raise Problem("Choose a cover image.")
        with store.db() as db:
            body = canonical(obj).decode()
            if request.form.get("action") == "publish":
                db.execute(
                    "insert into models values(?,?,1) on conflict(id) do update set data=excluded.data,published=1",
                    (mid, body),
                )
                db.execute("delete from drafts where id=?", (mid,))
            else:
                db.execute("insert or ignore into models values(?,?,0)", (mid, body))
                db.execute("insert or replace into drafts values(?,?)", (mid, body))
        return redirect(
            "/m/"
            + mid
            + ("" if request.form.get("action") == "publish" else "?preview=1"),
            303,
        )

    @app.get("/covers/<cid>")
    def cover(cid):
        if not re.fullmatch("[0-9a-f]{32}", cid):
            abort(404)
        path = root / "covers" / (cid + ".webp")
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype="image/webp")

    return app


if __name__ == "__main__":
    from waitress import serve

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=4173)
    args = parser.parse_args()
    serve(
        create_app(),
        host=os.environ.get("PP_BIND", "127.0.0.1"),
        port=args.port,
        threads=6,
    )
