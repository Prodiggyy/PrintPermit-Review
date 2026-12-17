"""Open one direct devnet channel, or check the existing channel without adding another."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fiber import BUYER, SELLER, UNIT, rpc


def main():
    seller = rpc(SELLER, "node_info")
    buyer = rpc(BUYER, "node_info")
    genesis = "0xd4cef48181d67b02e518b4628aa094f6f48396e2b417d78fbe652a2e816bbf3d"
    if (
        buyer["chain_hash"] != genesis
        or seller["chain_hash"] != genesis
        or buyer["pubkey"] == seller["pubkey"]
    ):
        raise SystemExit("Expected two distinct nodes on the pinned OffCKB genesis.")

    def channels():
        return [
            c
            for c in rpc(BUYER, "list_channels", {})["channels"]
            if c["pubkey"] == seller["pubkey"]
        ]

    if not channels():
        rpc(
            BUYER,
            "open_channel",
            {
                "pubkey": seller["pubkey"],
                "funding_amount": hex(4000 * UNIT),
                "public": True,
            },
        )
    for _ in range(120):
        c = next(
            (c for c in channels() if c["state"]["state_name"] == "ChannelReady"), None
        )
        if c:
            print(
                "Direct devnet channel ready. Buyer outbound liquidity:",
                int(c["local_balance"], 16) / UNIT,
                "CKB",
            )
            return
        time.sleep(1)
    raise SystemExit(
        "The local funding transaction is awaiting confirmation. Run the same command to check again."
    )


if __name__ == "__main__":
    main()
