"""Run against the dedicated local QA instance. All purchases use its real direct channel."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("url")
    arg.add_argument("data", type=Path)
    arg.add_argument("out", type=Path)
    arg.add_argument("--video", action="store_true")
    args = arg.parse_args()
    assert args.url.startswith("http://127.0.0.1:")
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    checks = []
    errors = []

    def check(name):
        checks.append(name)
        print("PASS", name, flush=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            reduced_motion="reduce",
            **(
                {
                    "record_video_dir": args.out / "video",
                    "record_video_size": {"width": 1440, "height": 900},
                }
                if args.video
                else {}
            ),
        )
        buyer = ctx.new_page()
        buyer.on("pageerror", lambda exc: errors.append(str(exc)))
        desktop = (1440, 900)

        def goto(page, path):
            target = urljoin(args.url, path)
            assert urlsplit(target).netloc == urlsplit(args.url).netloc
            page.goto(target, wait_until="networkidle")

        def snap(page, name):
            for w, h in [desktop, (1366, 768), (390, 844), (360, 800), (820, 900)]:
                page.set_viewport_size({"width": w, "height": h})
                page.evaluate("document.fonts.ready")
                page.wait_for_timeout(80)
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                ), (name, w)
                if name == "listing" and w == 1366:
                    assert page.locator("#review").bounding_box()["y"] + 48 < 768
                page.screenshot(
                    path=args.out / f"{name}-{w}.png", animations="disabled"
                )
            page.set_viewport_size({"width": desktop[0], "height": desktop[1]})

        goto(buyer, "/")
        expect(buyer.get_by_role("heading", name="Helix Desk Cup")).to_be_visible()
        buyer.keyboard.press("Tab")
        expect(buyer.get_by_text("Skip to content")).to_be_focused()
        buyer.keyboard.press("Enter")
        buyer.get_by_role("button", name="Opening", exact=True).click()
        expect(buyer.locator("#hero")).to_have_attribute("src", "/static/opening.webp")
        buyer.keyboard.press("ArrowRight")
        expect(buyer.locator("#hero")).to_have_attribute("src", "/static/detail.webp")
        buyer.get_by_role("button", name="Studio view", exact=True).click()
        buyer.locator("#view3d").click()
        expect(buyer.locator("dialog")).to_be_visible()
        buyer.locator("#mesh").focus()
        buyer.keyboard.press("ArrowRight")
        buyer.keyboard.press("+")
        buyer.locator("#reset3d").click()
        buyer.keyboard.press("Escape")
        expect(buyer.locator("dialog")).not_to_be_visible()
        check("Gallery, keyboard navigation, 3D orbit/zoom/reset and dialog dismissal")
        buyer.locator("#dec").click()
        expect(buyer.locator("#total")).to_have_text("4 CKB")
        buyer.locator("#inc").click()
        expect(buyer.locator("#total")).to_have_text("6 CKB")
        buyer.locator("h1").click()
        snap(buyer, "listing")
        buyer.locator("#review").click()
        expect(buyer.locator("#pay")).to_contain_text("Pay 6 CKB")
        snap(buyer, "checkout")
        buys = buyer.url
        buyer.locator("#pay").click()
        expect(buyer.get_by_role("heading", name="License ready")).to_be_visible(
            timeout=30000
        )
        snap(buyer, "success")
        with buyer.expect_download() as download:
            buyer.get_by_text("Download STL", exact=False).click()
        downloaded = Path(download.value.path()).read_bytes()
        assert (
            hashlib.sha256(downloaded).digest()
            == hashlib.sha256((root / "fixtures" / "helix-v1.stl").read_bytes()).digest()
        )
        buyer.reload()
        expect(buyer.get_by_role("heading", name="License ready")).to_be_visible()
        check(
            "Explicit 6 CKB payment settled and decrypted STL matches private master after refresh"
        )
        buyer.get_by_role("link", name="View permit").click()
        snap(buyer, "permit")
        buyer.pdf(
            path=args.out / "sample-permit.pdf", format="A4", print_background=True
        )
        with buyer.expect_download() as f:
            buyer.get_by_role("link", name="Download signed file").click()
        signed = json.loads(Path(f.value.path()).read_bytes())
        public = buyer.get_by_role("link", name="Verify this permit").get_attribute(
            "href"
        )
        other = browser.new_context()
        visitor = other.new_page()
        goto(visitor, public)
        expect(visitor.get_by_text("Signature verified")).to_be_visible()
        assert "Cedar Print Co." not in visitor.locator("main").inner_text()
        assert visitor.request.get(buys + "/stl").status == 404
        goto(visitor, "/verify")
        signed["permit"]["agreement"]["quantity"] = 144
        visitor.locator("input[type=file]").set_input_files(
            {
                "name": "changed.json",
                "mimeType": "application/json",
                "buffer": json.dumps(signed).encode(),
            }
        )
        visitor.get_by_role("button", name="Verify signature").click()
        expect(visitor.get_by_text("Verification failed")).to_be_visible()
        other.close()
        check(
            "Signed permit, private shop access, privacy-safe verification and rejection of modified file"
        )
        goto(buyer, "/permits")
        snap(buyer, "history")
        buyer.get_by_text("License more", exact=True).click()
        buyer.locator("#copies").fill("14")
        expect(buyer.locator("#total")).to_have_text("24 CKB")
        buyer.locator("#review").click()
        expect(buyer.get_by_text("Monthly cap saving")).to_be_visible()
        buyer.locator("#pay").click()
        expect(buyer.get_by_role("heading", name="License ready")).to_be_visible(
            timeout=30000
        )
        monthly = buyer.url
        goto(buyer, "/")
        expect(buyer.locator("#review")).to_contain_text("View monthly permit")
        buyer.locator("#review").click()
        expect(buyer).to_have_url(monthly)
        check("Second purchase reaches cap; subsequent access reuses settled order")
        ctx.close()
        editor = browser.new_context(viewport={"width": 1440, "height": 900})
        page = editor.new_page()
        goto(page, "/studio")
        expect(page.locator("input[type=password]")).to_be_visible()
        page.locator("input[name=access]").fill(
            (args.data / "studio.access").read_bytes().hex()
        )
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Designer studio")).to_be_visible()
        snap(page, "studio")
        page.get_by_role("link", name="New model").click()
        page.locator("[name=title]").fill("Workshop proof cup")
        page.locator("[name=stl]").set_input_files(root / "fixtures" / "helix-v1.stl")
        page.locator("[name=cover]").set_input_files(root / "static" / "opening.webp")
        page.locator("button[value=draft]").click()
        expect(page.get_by_role("link", name="Edit and publish")).to_be_visible()
        page.get_by_role("link", name="Edit and publish").click()
        page.locator("button[value=publish]").click()
        expect(page.get_by_role("heading", name="Workshop proof cup")).to_be_visible()
        expect(page.locator("#review")).to_be_visible()
        check(
            "Separate studio login, checked STL and image upload, draft preview and publication"
        )
        assert not errors, errors
        check(
            "Five viewport overflow checks on six surfaces; no uncaught buyer JavaScript errors"
        )
        editor.close()
        browser.close()
    (args.out / "browser-results.json").write_text(
        json.dumps({"passed": checks, "page_errors": errors}, indent=2)
    )
    for w in (1440, 1366, 390, 360, 820):
        thumbs = []
        for name in ["listing", "checkout", "success", "permit", "history", "studio"]:
            im = Image.open(args.out / f"{name}-{w}.png")
            im.thumbnail((480, 380))
            thumbs.append((name, im.copy()))
        cw = max(i.width for _, i in thumbs) + 8
        ch = max(i.height for _, i in thumbs) + 25
        contact = Image.new("RGB", (3 * cw, 2 * ch), "#ffffff")
        d = ImageDraw.Draw(contact)
        for i, (n, im) in enumerate(thumbs):
            x = (i % 3) * cw
            y = (i // 3) * ch
            contact.paste(im, (x, y))
            d.text((x, y + im.height + 3), n, fill="black")
        contact.save(args.out / f"contact-{w}.jpg", quality=88)


if __name__ == "__main__":
    main()
