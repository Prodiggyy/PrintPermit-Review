# PrintPermit

A customer wants three 3D-printed desk cups. The shop can print them, but does it have permission to sell them?

With PrintPermit, the designer sends one link. The shop chooses three copies, pays the royalty, and gets the print file and a signed permit it can keep with the order. If the same design keeps selling, a monthly cap puts a ceiling on the shop’s cost.

**[Open the shop](https://printpermit-production.up.railway.app/) · [Watch the 90-second demo](https://printpermit-production.up.railway.app/demo/) · [Check a signed permit](https://printpermit-production.up.railway.app/demo/#proof)**

[![Helix Desk Cup in terracotta, the design used in the walkthrough](static/share-helix-desk-cup.jpg)](https://printpermit-production.up.railway.app/)

[Try it](#try-it-without-an-account) · [Run locally](#run-a-checkout-on-windows) · [Check the files](#verify-the-permit-and-print-file) · [Test results](docs/testing.md) · [How payment works](docs/architecture.md) · [Business case](docs/business.md)

## Try it without an account

1. [Review a three-cup order](https://printpermit-production.up.railway.app/review/helix-desk-cup?copies=3). Switch from **First order** to **Near the cap**, then **Cap reached**. The price drops from 6 to 2 to 0 test CKB. These examples use the checkout calculation and move no funds.
2. [Watch the purchase](https://printpermit-production.up.railway.app/demo/). Jump to **0:37** for the Fiber payment and **0:50** for verification. The [recorded payments](static/recorded-orders.json) match the three purchases in the video.
3. [Change the permit](https://printpermit-production.up.railway.app/demo/#proof) from three copies to four. The signature fails. Restore three and it passes again.

The hosted shop requires a private code to spend test funds or download an STL. You can run the full checkout locally without a code or an external wallet.

## What happens on a repeat order?

The Helix Desk Cup costs 2 CKB per copy. Only settled royalties for the same shop and design count toward the 30 CKB cap each UTC month.

| Order | Copies | Due now | Paid this month |
| --- | ---: | ---: | ---: |
| First order | 3 | 6 CKB | 6 CKB |
| Another customer | 11 | 22 CKB | 28 CKB |
| The cap kicks in | 3 | 2 CKB | 30 CKB |
| One more batch | 8 | 0 CKB | 30 CKB |

The third order grants unlimited copies for the rest of the month. The fourth reuses that permit. A different shop still pays 6 CKB for three cups. We checked both cases in a [six-order trial](static/trial.json).

## Run a checkout on Windows

Use 64-bit Windows, Python 3.11 with the Windows launcher, Node.js 22 or newer, and the built-in `curl.exe` and `tar`. In PowerShell, from the repository root, run

~~~powershell
py -3.11 start.py
~~~

This review build uses four simple [test models](fixtures/). The photos show the designer’s original collection. Your local checkout delivers a sample shape with its own dimensions, file hash and signed permit. You can also publish an STL of your own in the studio.

The first run downloads dependencies, starts two local Fiber nodes and funds a test channel. Wait for the local URL, then open [the shop](http://127.0.0.1:4173/). Buy three copies, download the STL and save the signed permit. Return to **My permits** to download the file again without paying twice.

To see the sale, open [the designer studio](http://127.0.0.1:4173/studio) in another browser profile. Run `py -3.11 start.py --studio-code` in a second terminal to display your local code. See [setup and troubleshooting](docs/testing.md) for shutdown, repeat runs and tests.

## Verify the permit and print file

The [public test run](fixtures/review-run.json) used the sample cup and card rest in this repository. After setup, run this command offline to check the [sample permit](fixtures/example-permit.json) against the issuer’s public key and the exact STL delivered in that run.

~~~powershell
.\.local\venv\Scripts\python.exe tools\verify_permit.py fixtures\example-permit.json --public-key d1e7067cf0e8fd91f6789393e496ad80b648285b472fc9d4931230a986ec6db2 --stl fixtures\helix-v1.stl
~~~

Expect a matching SHA-256 digest and **3 physical copies**. The example has its own issuer. For a new purchase, use the public key of the installation that issued it.

## Where to look in the code

| Question | Start here |
| --- | --- |
| Who can publish, buy or download a file? | [Web routes](app.py) and [hosted access rules](cloud/launch.py) |
| How is a quote priced and a permit issued? | [Order ledger](ledger.py) |
| How does a payment unlock the file? | [Fiber client](fiber.py) and [settlement sequence](docs/architecture.md) |
| Can I reproduce all six jobs? | [Test instructions](docs/testing.md) and [trial script](tools/check_workflow.py) |
| When would a shop choose this over a subscription? | [Three-cup cost breakdown](docs/business.md) |

**About the files.** The hosted demonstration and recording use the original designs. Those STLs and the tools that make them stay private. The public samples let you reproduce payment and delivery with different files. Each run has its own signing key and payment hashes.

The demo uses test CKB, sample shops and evaluation permits. One operator hosts both nodes and the signing key. A signature records the grant. It cannot count physical prints. The trial involved no independent shops or retail sales.
