"""Test-only synchronous runner. No scheduler, network or production imports."""
from dataclasses import dataclass
from hashlib import sha256
import json
from .contracts import Account, Adapter, Checkpoints, Connection, Outcome, Sink

@dataclass(frozen=True)
class Result:
    outcome: Outcome
    discovered: int = 0
    accepted: int = 0
    unchanged: int = 0
    failed: int = 0

def synchronize(account: Account, adapter: Adapter, sink: Sink, checkpoints: Checkpoints) -> Result:
    if adapter.retailer != account.retailer or not adapter.capabilities.itemized_receipts:
        return Result(Outcome.UNSUPPORTED)
    try:
        status = adapter.status(account)
        if status != Connection.CONNECTED:
            return Result(Outcome(status.value))
        discovery = adapter.discover(account)
    except Exception:
        return Result(Outcome.TRANSIENT_ERROR)
    accepted = unchanged = failed = 0
    seen = set()
    for key in dict.fromkeys(discovery.order_keys):
        try:
            receipt = dict(adapter.receipt(account, key))
            rid = receipt["receipt_id"]
            if not isinstance(rid, str) or not rid or receipt["retailer"] != account.retailer:
                raise ValueError("Invalid receipt identity")
            if receipt.get("household") not in ("tulsa", "rexburg", "unknown"):
                raise ValueError("Missing household evidence")
            if rid in seen:
                raise ValueError("Duplicate receipt identity")
            seen.add(rid)
            digest = sha256(json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            if checkpoints.get(account, rid) == digest:
                unchanged += 1
                continue
            sink.accept(receipt)
            checkpoints.put(account, rid, digest)
            accepted += 1
        except Exception:
            failed += 1
    return Result(Outcome.COMPLETE if discovery.complete and not failed else Outcome.PARTIAL,
                  len(set(discovery.order_keys)), accepted, unchanged, failed)
