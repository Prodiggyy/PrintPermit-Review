"""Verify a downloaded permit with a previously trusted Form Studio public key."""

import argparse
import base64
import hashlib
import json
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--public-key", required=True)
    parser.add_argument(
        "--stl", type=Path, help="Compare this file with the signed model digest"
    )
    args = parser.parse_args()
    try:
        data = json.loads(args.file.read_bytes())
        permit = data["permit"]
        if (
            permit["schema"] != "printpermit/1"
            or permit["issuer_key"] != args.public_key
        ):
            raise ValueError
        msg = json.dumps(
            permit,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(args.public_key)).verify(
            base64.b64decode(data["signature"], validate=True), msg
        )
    except (OSError, ValueError, KeyError, TypeError, InvalidSignature):
        raise SystemExit("Verification failed.")
    q = permit["agreement"]
    if args.stl is not None:
        try:
            with args.stl.open("rb") as model:
                digest = hashlib.file_digest(model, "sha256").hexdigest()
        except OSError:
            raise SystemExit("Could not read the STL.") from None
        if digest != q["listing"]["hash"]:
            raise SystemExit(
                "The signature is valid, but this STL does not match the permit."
            )
        print("STL matches the signed SHA-256 digest.")
    print(
        f"Verified Form Studio signature for {q['listing']['title']}, order {q['order']}."
    )
    print(
        "Rights:",
        f"unlimited through Unix timestamp {q['through']} UTC"
        if q["unlimited"]
        else f"{q['quantity']} physical copies",
    )
    print("Model SHA-256:", q["listing"]["hash"])


if __name__ == "__main__":
    main()
