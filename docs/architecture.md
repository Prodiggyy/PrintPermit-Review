# From a quote to a printable file

[Back to the README](../README.md) · [Reproduce the checkout](testing.md)

The shop sells a physical object to its customer. The Fiber payment you see in PrintPermit goes from the shop to the designer for the right to make and sell that object. The designer sets the price and the terms. The customer never needs a PrintPermit account.

In a local checkout the sample files stand in for the private catalog. They follow the same encryption, payment and signing path. The original print files and their design scripts are excluded from this repository.

## Follow one order

1. **Publish.** The [studio](../app.py) validates the model and its cover. The server keeps the master STL in private storage. Public listings show images and a simplified exterior mesh. A draft edit leaves the current listing intact until the designer publishes it.
2. **Quote.** The [ledger](../ledger.py) records the buyer, designer, version, file digest, quantity, license terms and amount in integer shannons. A SQLite write transaction prevents two confirmations from spending the same remaining allowance. A prior monthly grant takes the shop back to its existing permit.
3. **Package.** For each paid order the server generates a fresh 32-byte key and encrypts the STL with AES-256-GCM. It authenticates the canonical quote as associated data. The SHA-256 digest of the key becomes the invoice payment hash. The key itself is the payment preimage.
4. **Settle.** The [Fiber client](../fiber.py) checks the invoice amount, network and payment hash. It asks the buyer node to pay with a zero fee limit on the direct channel. The buyer must report `Success`, the seller must report `Paid` and the returned preimage must hash to the agreed commitment.
5. **Deliver.** The issuer signs the permit with Ed25519. The server checks the buyer session, authenticates the encrypted package and compares the decrypted bytes to the signed file digest. A repeat download uses the settled order without a second payment.

The encrypted delivery follows the [Fiber encrypted data payment example](https://www.fiber.world/docs/build/encrypted-data-payment). A payment hash can match an invoice to an order. It does not let a stranger reconstruct the private channel’s balances.

## What if something goes wrong?

| Failure | What the shop sees |
| --- | --- |
| The response disappears after payment | Reopen the order. The app checks the saved payment hash on both nodes before deciding whether to retry. |
| One side has yet to confirm | The order remains pending and the print file stays locked. |
| A package is damaged | An authorized buyer can restore it from the matching private master without paying again. |
| Someone edits the number of copies | Signature verification fails, even if the STL is unchanged. |
| Someone swaps the STL | The file digest differs, even if the permit is genuine. |

## Who has to be trusted?

One operator holds the sample wallets, original models, signing key and decryption service. Test shops have separate order histories but use a shared buyer node. The operator can access the master files. The shop relies on the operator to associate a designer with the correct signing key.

The signature authenticates what that issuer granted. It cannot establish ownership of a design, prevent copying after download or count physical prints. The evaluation permits confer no commercial rights.

## Hosted deployment

The [Docker image](../Dockerfile) starts [one web process](../cloud/launch.py) with local nodes. Route HTTPS to port 8080 and check `/healthz`. The public pages can start while the nodes restore. Keep all RPC ports private. The [Railway configuration](../railway.toml) uses a single replica.

Set these in the host’s secret manager. No credentials are bundled.

| Setting | Purpose |
| --- | --- |
| `PP_HOST` | Public hostname without scheme or path. Railway can provide `RAILWAY_PUBLIC_DOMAIN` instead. |
| `PP_SHOP_ACCESS` and `PP_STUDIO_ACCESS` | Two distinct random codes of 24–128 letters, digits, underscores or hyphens. |
| `PP_STORAGE_KEY` | A separate random secret of at least 32 characters for encrypted checkpoints. Keep the same key on restore. |
| `PP_STATE` | Alphanumeric storage prefix. Use a distinct value for each environment. |
| `PP_S3_BUCKET`, `PP_S3_ENDPOINT`, `PP_S3_REGION`, `PP_S3_ACCESS_KEY_ID`, `PP_S3_SECRET_ACCESS_KEY` | Private object storage for the [checkpoint service](../cloud/durable.py). |

The store is checkpointed as purchases change. The nodes are checkpointed on clean shutdown. An abrupt host loss can leave the node checkpoint behind the order store. Keep this deployment on test funds.
