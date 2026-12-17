# Check the result yourself

[Back to the README](../README.md) · [Payment and delivery](architecture.md)

## Two sets of files

[The public review run](../fixtures/review-run.json) uses the test shapes included here. Its [signed permit](../fixtures/example-permit.json) matches [this sample cup](../fixtures/helix-v1.stl). Verify the pair with the [offline command](../README.md#verify-the-permit-and-print-file). All newly issued sample permits refer to their own file bytes.

The hosted demo, video and evidence below use the original designs. The private STL has a different digest. Comparing the hosted cup permit with the public test cup should fail.

## What the evidence shows

| Evidence | What to check |
| --- | --- |
| [Walkthrough](https://printpermit-production.up.railway.app/demo/) · [Local MP4](../media/walkthrough.mp4) · [Captions](../media/walkthrough.srt) | The designer publishes terms. The shop pays, downloads the cup and verifies its permit. Compare the [three payment hashes](../static/recorded-orders.json) with the recording. |
| [Six-job trial](../static/trial.json) | Two sample shops share a funded buyer node. Five transfers debit the buyer and credit the designer by 39 test CKB in total. The fourth job reuses a monthly permit with no change to either balance. |
| [Signed example](../static/example-permit.json) | The first trial payment hash and the cup’s SHA-256 digest appear in the signed data. The [standalone verifier](../tools/verify_permit.py) checks both the signature and the actual STL when given `--stl`. |
| [Hosted recovery check](../media/hosted-check.json) | A separate online purchase checks that another browser cannot download the file and that the signer, download and channel survive a restart. |
| [Catalog check](../media/payment-evidence.json) | The other designs have separate print files, prices and payment records. |

The film, six-job trial, catalog check and hosted recovery check were separate runs on private devnets. Their payment hashes differ. The reports contain observations from the nodes. The instructions below let you make new payments and compare both balances yourself.

## Run the automated tests

Use Python 3.11. The tests run without a wallet, a hosted account or a running devnet. In PowerShell, from the root of a fresh clone, run

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q tests
~~~

On macOS or Linux use `python3.11 -m venv .venv` and `.venv/bin/python` for those commands. The native devnet launcher below targets Windows.

- [Ledger tests](../tests/test_ledger.py) exercise simultaneous orders, lost payment responses, expiry, file recovery, shop isolation and publication. A simulated payment client makes failures repeatable.
- [Checkpoint tests](../tests/test_cloud.py) use an in-memory bucket to exercise recovery, corrupt archives and stale writers.
- [Public page tests](../tests/test_public.py) check price examples, signed records and public metadata.
- [Verifier tests](../tests/test_verifier.py) use the public sample cup and cover a one-byte edit, an altered quantity and the wrong signing key.

## Repeat all six orders on Fiber

Use the [Windows prerequisites](../README.md#run-a-checkout-on-windows). Keep other checkouts idle while the script measures the two channel balances.

~~~powershell
py -3.11 start.py --devnet-only
.\.local\venv\Scripts\python.exe tools\check_workflow.py .local\trial-one
~~~

The first command sets up OffCKB 0.5.1, CKB 0.208.0 and Fiber 0.9.0. The second checks the devnet genesis and two distinct node identities. It uses temporary shop data and spends 39 test CKB. Each run needs a new destination, such as `.local\trial-two`.

The [script](../tools/check_workflow.py) sends requests through Flask’s test clients. It reads the invoice and payment from the live nodes for each paid job. It checks blocked access before payment, the signed quantity, changed file detection, another shop’s access, repeat downloads and recovery after reopening the app.

You should see **All six jobs matched both channel balances and the designer ledger.** The private output folder holds `job-check.json`, `demo-permit.json`, `issuer.txt` and `purchase.stl`. Keep those files local.

## Local setup notes

- Start the web app with `py -3.11 start.py`. The first run needs internet access and time for channel funding. If funding is still pending, rerun the command to check the same channel.
- If Node is outside your PATH, pass `--node` with its full executable path. Use Node 22 or newer.
- Keep the same browser profile to revisit purchases. A fresh private window gives you another shop. Run `py -3.11 start.py --studio-code` after the first start to get the local designer code.
- The default port is 4173. For another web port, run `py -3.11 start.py --port 4180`. The local CKB RPC and proxy use 18514 and 18516. Fiber uses 22714 and 22715. Keep them bound to loopback.
- Stop the foreground web app with Ctrl+C. Stop the local devnet with `py -3.11 start.py --stop-devnet`. Reuse the same `.local` directory for existing purchases, keys and wallet state.

The original cup’s slicing estimate used PrusaSlicer 2.9.4 at 0.2 mm per layer, a 0.4 mm nozzle and 15% infill. No physical print was made.

AI tools assisted with implementation, design iterations, documentation and test automation.
