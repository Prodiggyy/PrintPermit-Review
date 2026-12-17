"use strict";
const one = (selector) => document.querySelector(selector);
const notice = (text) => {
  const node = one("#notice");
  if (node) node.textContent = text;
};
const csrf = one('meta[name="csrf-token"]')?.content;

const playFilm = one("#play-walkthrough");
if (playFilm) {
  const video = one(".demo-page video");
  playFilm.hidden = false;
  video.hidden = true;
  video.addEventListener("error", () => {
    one("#film-fallback").hidden = false;
  });
  const chapters = [...document.querySelectorAll(".chapters button")];
  const markTime = () => {
    const active = chapters.filter(btn => Number(btn.dataset.time) <= video.currentTime).pop();
    for (const btn of chapters) {
      if (btn === active) btn.setAttribute("aria-current", "step");
      else btn.removeAttribute("aria-current");
    }
  };
  const playAt = async (start) => {
    playFilm.hidden = true;
    video.hidden = false;
    one("#film-fallback").hidden = true;
    try {
      video.currentTime = start;
      await video.play();
    } catch (error) {
      if (error.name !== "AbortError") one("#film-fallback").hidden = false;
    }
  };
  playFilm.onclick = () => { playAt(0); video.focus(); };
  one(".chapters").hidden = false;
  for (const btn of chapters) {
    btn.onclick = () => {
      playAt(Number(btn.dataset.time));
      if (video.getBoundingClientRect().top < 0) video.scrollIntoView({block: "nearest"});
    };
  }
  video.addEventListener("timeupdate", markTime);
  video.addEventListener("seeked", markTime);
}

const scenarios = one("#scenario-pick");
if (scenarios) {
  scenarios.hidden = false;
  const choices = scenarios.querySelectorAll("button");
  for (const button of choices) {
    button.onclick = () => {
      for (const other of choices) {
        other.setAttribute("aria-pressed", String(button === other));
        document.getElementById(other.getAttribute("aria-controls")).hidden = button !== other;
      }
    };
  }
}

async function requestJSON(url, body) {
  const options =
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify(body),
        };
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw Error(
      "The service could not respond. Check your connection and try again.",
    );
  }
  if (!response.ok) {
    const error = Error(data.error || "The request could not be completed.");
    error.status = response.status;
    error.warming = data.warming === true;
    throw error;
  }
  return data;
}

const listing = one("[data-listing]");
if (listing) {
  const input = one("#copies");
  const model = listing.dataset;
  const unit = BigInt(model.unit);
  const paid = BigInt(model.paid);
  const cap = model.cap === "" ? null : BigInt(model.cap);
  function money(n) {
    const fraction = (n % 100000000n)
      .toString()
      .padStart(8, "0")
      .replace(/0+$/, "");
    return (n / 100000000n).toString() + (fraction ? "." + fraction : "");
  }
  function update() {
    const qty = Number(input.value);
    const valid = Number.isInteger(qty) && qty >= 1 && qty <= 10000;
    const btn = one("#review");
    if (btn) btn.disabled = !valid;
    one("#dec").disabled = qty <= 1;
    one("#inc").disabled = qty >= 10000;
    if (!valid) {
      one("#total").textContent = "—";
      one("#rights").textContent = "Enter a whole number of physical copies.";
      if (cap !== null) one("#capcopy").textContent = money(paid) + " CKB paid this month.";
      notice("Choose between 1 and 10,000 copies.");
      return;
    }
    notice("");
    const normal = unit * BigInt(qty);
    const amount = cap !== null && paid + normal >= cap ? cap - paid : normal;
    const unlimited = cap !== null && normal + paid >= cap;
    one("#total").replaceChildren(
      document.createTextNode(money(amount) + " "),
      Object.assign(document.createElement("span"), { textContent: "CKB" }),
    );
    one("#rights").textContent = unlimited
      ? "Print and sell unlimited copies through " +
        model.end +
        " UTC. Keep the STL private."
      : "Print and sell " +
        qty +
        " physical " +
        (qty === 1 ? "copy" : "copies") +
        ". Keep the STL private.";
    if (cap !== null) {
      const progress = paid > 0n ? money(paid) + " CKB paid. " : "";
      const saving = normal > amount ? "Save " + money(normal - amount) + " CKB. " : "";
      one("#capcopy").textContent =
        paid >= cap
          ? "Monthly permit active. No further royalty."
          : unlimited
            ? progress + saving + "Unlimited through " + model.end + " UTC."
            : progress + money(cap - paid) + " CKB to unlimited copies this month.";
    }
    if (btn)
      btn.firstChild.textContent =
        amount === 0n ? "View monthly permit " : "Review license ";
  }
  input.addEventListener("input", update);
  one("#dec").onclick = () => {
    input.value = String(Math.max(1, Number(input.value) - 1));
    update();
  };
  one("#inc").onclick = () => {
    input.value = String(Math.min(10000, Number(input.value) + 1));
    update();
  };
  update();
  const review = one("#review");
  if (review)
    one("#license-form").onsubmit = async (event) => {
      event.preventDefault();
      review.disabled = true;
      try {
        const result = await requestJSON("/quotes", {
          model: model.model,
          quantity: Number(input.value),
          stamp: model.stamp,
        });
        window.location.assign(result.url);
      } catch (e) {
        notice(e.message);
        review.disabled = false;
      }
    };
  const thumbs = [...document.querySelectorAll(".thumb")];
  function selectView(button) {
    thumbs.forEach((t) => t.setAttribute("aria-pressed", String(t === button)));
    one("#hero").src = button.dataset.image;
    one("#hero").alt = button.dataset.alt;
    one("#image-caption").textContent = button.dataset.alt;
    one("#viewlabel").textContent = button.dataset.caption;
    one("#index").textContent = button.dataset.index.padStart(2, "0");
  }
  thumbs.forEach((btn, i) => {
    btn.onclick = () => selectView(btn);
    btn.onkeydown = (e) => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      const next =
        thumbs[
          (i + (e.key === "ArrowRight" ? 1 : thumbs.length - 1)) % thumbs.length
        ];
      selectView(next);
      next.focus();
    };
  });
}

const checkout = one("[data-order]");
if (checkout && checkout.dataset.status !== "settled") {
  const pay = one("#pay");
  const base = "/orders/" + checkout.dataset.order;
  let timer;
  let channelTimer;
  let startingChannel = false;
  const waitForChannel = async () => {
    clearTimeout(channelTimer);
    startingChannel = true;
    pay.disabled = true;
    try {
      if ((await requestJSON("/network-ready")).ready) {
        startingChannel = false;
        notice("");
        pay.disabled = false;
        return;
      }
      notice("Starting the test payment network. This can take a minute. Keep this page open to confirm your order.");
    } catch {
      notice("Reconnecting to the test payment network…");
    }
    channelTimer = setTimeout(waitForChannel, 3500);
  };
  function display(status) {
    clearTimeout(timer);
    if (
      status === "settled" ||
      (["failed", "expired"].includes(status) &&
        status !== checkout.dataset.status)
    ) {
      location.reload();
      return;
    }
    if (!pay) return;
    if (status === "pending") {
      notice("Waiting for the designer to receive your payment…");
      pay.disabled = true;
      timer = setTimeout(poll, 1200);
    } else if (status === "sending" || status === "prepared") {
      notice(
        "This purchase is saved. Resume to check the payment and continue.",
      );
      pay.disabled = false;
    }
  }
  async function poll() {
    try {
      display((await requestJSON(base + "/status")).status);
    } catch (e) {
      notice(e.message + " Your purchase is saved.");
      if (pay && !startingChannel) pay.disabled = false;
    }
  }
  if (pay)
    one("#payment-form").onsubmit = async (event) => {
      event.preventDefault();
      clearTimeout(timer);
      clearTimeout(channelTimer);
      pay.disabled = true;
      notice("Confirming your payment…");
      try {
        display((await requestJSON(base + "/pay", {})).status);
      } catch (e) {
        notice(e.message);
        if (e.warming) {
          waitForChannel();
          return;
        }
        if (e.status === 409) {
          one("#fresh-review").hidden = false;
          pay.hidden = true;
          return;
        }
        pay.disabled = false;
        pay.firstChild.textContent = "Resume purchase ";
      }
    };
  if (pay) {
    if (pay.dataset.checkChannel && checkout.dataset.status === "quoted") {
      waitForChannel();
    }
    poll();
    if (checkout.dataset.status === "quoted")
      setTimeout(poll, (Number(checkout.dataset.ttl) + 1) * 1000);
  }
}
const stlCheck = one("#check-model");
if (stlCheck && window.crypto?.subtle) {
  one(".check-model").hidden = false;
  const result = one("#model-result");
  stlCheck.onchange = async () => {
    const file = stlCheck.files[0];
    delete result.dataset.match;
    if (!file) { result.textContent = ""; return; }
    if (file.size > 24 * 1024 * 1024 || !file.name.toLowerCase().endsWith(".stl")) {
      result.textContent = "Choose a PrintPermit STL up to 24 MB.";
      return;
    }
    result.textContent = "Checking the file…";
    try {
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      if (file !== stlCheck.files[0]) return;
      const hex = Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("");
      const match = hex === stlCheck.dataset.digest;
      result.dataset.match = String(match);
      result.textContent = match
        ? "File verified. This STL matches the signed permit."
        : "File mismatch. Download the original STL before printing.";
    } catch {
      if (file === stlCheck.files[0]) result.textContent = "Could not read this file. Choose it again.";
    }
  };
}

document.querySelectorAll("[data-share]").forEach((button) => {
  const original = button.textContent;
  const shareJob = button.closest(".share-job");
  if (shareJob) shareJob.hidden = false;
  let reset;
  button.onclick = async () => {
    const url = new URL(button.dataset.share, location.origin);
    if (shareJob) {
      const qty = one("#copies");
      if (!qty.reportValidity()) return;
      url.searchParams.set("copies", String(qty.valueAsNumber));
    }
    const link = url.href;
    const feedback = one("#share-feedback");
    feedback.hidden = false;
    try {
      await navigator.clipboard.writeText(link);
      feedback.textContent = "Listing link copied.";
      button.textContent = "Link copied";
      if (shareJob) feedback.classList.add("sr");
      clearTimeout(reset);
      reset = setTimeout(() => { button.textContent = original; feedback.hidden = true; }, 2400);
    } catch {
      clearTimeout(reset);
      feedback.classList.remove("sr");
      feedback.textContent = "Listing link: " + link;
      feedback.scrollIntoView({ block: "nearest" });
    }
  };
});
if (one("#print")) one("#print").onclick = () => window.print();
if (one("#capped")) {
  const toggle = () => {
    one("#cap-field").disabled = !one("#capped").checked;
  };
  one("#capped").onchange = toggle;
  toggle();
}
document.addEventListener("click", (e) => {
  const menu = one(".account");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.addEventListener("keydown", (e) => {
  const menu = one(".account");
  if (e.key === "Escape" && menu?.open) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});

if (one("#view3d")) {
  const modal = one("#viewer"),
    canvas = one("#mesh"),
    ctx = canvas.getContext("2d");
  let centerZ = 47,
    radius = 70.5;
  let mesh,
    az = -0.9,
    el = 0.44,
    zoom = 1,
    drag,
    frame;
  function draw() {
    if (!mesh || !modal.open) return;
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    const dpr = Math.min(devicePixelRatio, 2);
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.scale(dpr, dpr);
    const scale = (Math.min(w, h) / (radius * 2)) * zoom;
    const sx = Math.sin(az),
      cx = Math.cos(az),
      sy = Math.sin(el),
      cy = Math.cos(el);
    const verts = mesh.vertices.map(([x, y, z]) => {
      const depth = cx * x + sx * y;
      return [
        w / 2 + scale * (-sx * x + cx * y),
        h / 2 - scale * ((z - centerZ) * cy - depth * sy),
        depth * cy + (z - centerZ) * sy,
      ];
    });
    const sorted = mesh.faces
      .map((f) => [f, verts[f[0]][2] + verts[f[1]][2] + verts[f[2]][2]])
      .sort((a, b) => a[1] - b[1]);
    for (const [f] of sorted) {
      const [a, b, c] = f.map((i) => verts[i]);
      const ax = (b[0] - a[0]) / scale,
        ay = (a[1] - b[1]) / scale,
        az = b[2] - a[2];
      const bx = (c[0] - a[0]) / scale,
        by = (a[1] - c[1]) / scale,
        bz = c[2] - a[2];
      const nx = ay * bz - az * by,
        ny = az * bx - ax * bz,
        nz = ax * by - ay * bx;
      const light =
        0.62 +
        (0.42 * (Math.abs(nz) * 0.5 + ny * 0.7 - nx * 0.48)) /
          (Math.hypot(nx, ny, nz) || 1);
      const shade = mesh.inner && f[2] >= mesh.inner
        ? 0.52 + 0.46 * (mesh.vertices[f[2]][2] / 96)
        : 1;
      const color =
        "rgb(" +
        (mesh.color || [184, 89, 49])
          .map((v) => Math.round(v * light * shade))
          .join(",") +
        ")";
      ctx.fillStyle = color;
      ctx.strokeStyle = color;
      ctx.lineWidth = 0.6;
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.lineTo(c[0], c[1]);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
  }
  function schedule() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(draw);
  }
  function zoomBy(n) {
    zoom = Math.max(0.65, Math.min(2.1, zoom * n));
    schedule();
  }
  function reset() {
    az = -0.9;
    el = 0.44;
    zoom = 1;
    schedule();
  }
  one("#view3d").onclick = async () => {
    modal.showModal();
    canvas.focus();
    try {
      if (!ctx) throw Error("Canvas unavailable");
      if (!mesh) {
        mesh = await requestJSON(one("#view3d").dataset.preview);
        const zs = mesh.vertices.map((v) => v[2]);
        centerZ = (Math.min(...zs) + Math.max(...zs)) / 2;
        radius =
          1.15 *
          Math.max(
            ...mesh.vertices.map(([x, y, z]) => Math.hypot(x, y, z - centerZ)),
          );
      }
      reset();
    } catch {
      modal.close();
      notice(
        "The 3D preview is unavailable. Use the studio images below the preview.",
      );
    }
  };
  one("#close3d").onclick = () => modal.close();
  one("#reset3d").onclick = reset;
  one("#zoomout").onclick = () => zoomBy(0.9);
  one("#zoomin").onclick = () => zoomBy(1.1);
  canvas.onpointerdown = (e) => {
    drag = [e.clientX, e.clientY];
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (!drag) return;
    az += (drag[0] - e.clientX) * 0.012;
    el = Math.max(-0.45, Math.min(1.4, el + (e.clientY - drag[1]) * 0.008));
    drag = [e.clientX, e.clientY];
    schedule();
  };
  canvas.onpointerup = canvas.onpointercancel = () => {
    drag = null;
  };
  canvas.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      zoomBy(e.deltaY > 0 ? 0.94 : 1.06);
    },
    { passive: false },
  );
  canvas.onkeydown = (e) => {
    if (
      ![
        "ArrowRight",
        "ArrowLeft",
        "ArrowUp",
        "ArrowDown",
        "+",
        "=",
        "-",
        "Home",
      ].includes(e.key)
    )
      return;
    e.preventDefault();
    if (e.key === "ArrowLeft") az -= 0.15;
    if (e.key === "ArrowRight") az += 0.15;
    if (e.key === "ArrowUp") el = Math.min(1.4, el + 0.12);
    if (e.key === "ArrowDown") el = Math.max(-0.45, el - 0.12);
    if (e.key === "+" || e.key === "=") zoomBy(1.1);
    if (e.key === "-") zoomBy(0.9);
    if (e.key === "Home") reset();
    schedule();
  };
  window.addEventListener("resize", schedule);
}
