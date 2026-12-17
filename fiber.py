"""Narrow, server-only RPC adapter for a pair of local Fiber v0.9.0 nodes."""

import hashlib
import json
import os
import urllib.error
import urllib.request
from typing import Any

BUYER = 22714
SELLER = 22715
UNIT = 100_000_000
transport = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class NodeUnavailable(Exception):
    pass


class RpcRejected(Exception):
    pass


def rpc(port: int, method: str, arg: dict | None = None) -> dict[str, Any]:
    if port not in {BUYER, SELLER, 18514}:
        raise ValueError("Unknown node")
    token = os.getenv("PP_BUYER_TOKEN" if port == BUYER else "PP_SELLER_TOKEN", "")
    headers = {"Content-Type": "application/json"}
    if token and port != 18514:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": [] if arg is None else [arg],
        }
    ).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/", data=body, headers=headers
    )
    try:
        with transport.open(req, timeout=5) as res:
            reply = json.load(res)
    except (OSError, ValueError) as exc:
        raise NodeUnavailable(
            "The local payment node is offline. Check its connection and try again."
        ) from exc
    if "error" in reply:
        # Never propagate an RPC request or response containing private material.
        msg = str(reply["error"].get("message", "")).lower()
        if "not found" in msg or "not exist" in msg:
            raise LookupError("Record unavailable")
        if "liquidity" in msg or "balance" in msg or "route" in msg:
            raise RpcRejected("The channel has insufficient available liquidity.")
        raise RpcRejected("The node declined the request.")
    return reply["result"]


class Fiber:
    network = "Devnet"

    def create(self, key: bytes, amount: int, ttl: int, order: str) -> str:
        h = "0x" + hashlib.sha256(key).hexdigest()
        try:
            existing = rpc(SELLER, "get_invoice", {"payment_hash": h})
        except LookupError:
            existing = None
        if existing:
            if (
                existing["invoice"]["currency"] != "Fibd"
                or int(existing["invoice"]["amount"], 16) != amount
                or existing["status"] != "Open"
            ):
                raise RpcRejected("The saved invoice is unavailable for this quote.")
            return str(existing["invoice_address"])
        remote = rpc(SELLER, "node_info")
        channels = rpc(BUYER, "list_channels", {})["channels"]
        if not any(
            c["state"]["state_name"] == "ChannelReady"
            and c.get("pubkey") == remote["pubkey"]
            and c.get("funding_udt_type_script") is None
            and int(c["local_balance"], 16) >= amount
            for c in channels
        ):
            raise RpcRejected(
                "The direct channel has insufficient available liquidity."
            )
        result = rpc(
            SELLER,
            "new_invoice",
            {
                "amount": hex(amount),
                "currency": "Fibd",
                "description": "PrintPermit " + order,
                "payment_preimage": "0x" + key.hex(),
                "hash_algorithm": "sha256",
                "expiry": hex(ttl),
            },
        )
        if (
            result["invoice"]["data"]["payment_hash"]
            != "0x" + hashlib.sha256(key).hexdigest()
        ):
            raise RpcRejected("Invoice commitment mismatch.")
        return str(result["invoice_address"])

    def send(self, invoice: str) -> None:
        if not invoice.startswith("fibd"):
            raise ValueError("Only isolated devnet invoices are supported")
        rpc(BUYER, "send_payment", {"invoice": invoice, "max_fee_amount": "0x0"})

    def read(self, payment_hash: str, amount: int) -> tuple[str, bytes | None, int]:
        query = {"payment_hash": "0x" + payment_hash}
        try:
            seller = rpc(SELLER, "get_invoice", query)
        except LookupError as exc:
            raise RpcRejected(
                "The seller cannot find the saved invoice. This purchase is preserved."
            ) from exc
        invoice = seller["invoice"]
        if (
            invoice["currency"] != "Fibd"
            or int(invoice["amount"], 16) != amount
            or invoice["data"]["payment_hash"] != query["payment_hash"]
        ):
            raise RpcRejected("The seller invoice differs from the agreed payment.")
        try:
            buyer = rpc(BUYER, "get_payment", query)
        except LookupError:
            if seller["status"] in ("Expired", "Cancelled"):
                return "expired", None, 0
            # A receiver which already saw the transfer is not evidence of an unsent payment.
            return ("unsent" if seller["status"] == "Open" else "pending", None, 0)
        if buyer["status"] == "Success" and seller["status"] == "Paid":
            preimage = bytes.fromhex(buyer["payment_preimage"][2:])
            if hashlib.sha256(preimage).hexdigest() != payment_hash:
                raise RpcRejected("The payment commitment could not be verified.")
            return "settled", preimage, int(buyer["fee"], 16)
        if buyer["status"] == "Failed" and seller["status"] in (
            "Open",
            "Expired",
            "Cancelled",
        ):
            return "failed", None, 0
        return "pending", None, 0
