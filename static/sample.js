"use strict";

// Only the disposable example issuer is trusted in this demonstration.
// The live shop has its own server-side verifier and a different key.
(async () => {
  const issuer = "b42eff720d8f801edb81342ae55aa637474c38ee2d4780fb520571a951ad24b2";
  const result = document.querySelector("#sample-result");
  const quantity = document.querySelector("#sample-qty");
  if (!result || !window.crypto?.subtle) return;
  function sorted(value) {
    if (Array.isArray(value)) return value.map(sorted);
    if (value === null || typeof value !== "object") return value;
    return Object.fromEntries(Object.keys(value).sort().map(k => [k, sorted(value[k])]));
  }
  try {
    const res = await fetch("/static/example-permit.json");
    if (!res.ok) throw Error("Example unavailable");
    const {permit, signature} = await res.json();
    if (permit.issuer_key !== issuer || permit.schema !== "printpermit/1" ||
        permit.agreement.quantity !== 3 || permit.agreement.unlimited) {
      throw Error("Unexpected example");
    }
    const key = await crypto.subtle.importKey("raw",
      Uint8Array.from(issuer.match(/../g), s => parseInt(s, 16)), "Ed25519", false, ["verify"]);
    const bytes = Uint8Array.from(atob(signature), c => c.charCodeAt(0));
    let sequence = 0;
    async function check() {
      const turn = ++sequence;
      const copy = sorted(permit);
      copy.agreement.quantity = Number(quantity.value);
      delete result.dataset.valid;
      result.textContent = "Checking signature…";
      try {
        const data = new TextEncoder().encode(JSON.stringify(copy));
        const valid = await crypto.subtle.verify("Ed25519", key, bytes, data);
        if (turn !== sequence) return;
        result.dataset.valid = String(valid);
        result.textContent = valid
          ? "Signature verified for " + copy.agreement.quantity + " copies."
          : "Signature invalid. This quantity is not signed.";
      } catch {
        if (turn === sequence) result.textContent = "Could not check the signature on this device.";
      }
    }
    quantity.value = String(permit.agreement.quantity);
    quantity.addEventListener("change", check);
    quantity.closest(".sample-edit").hidden = false;
    await check();
  } catch {
    result.textContent = "Live verification unavailable. Download the example and check it with the test issuer’s key in the six-job results.";
  }
})();
