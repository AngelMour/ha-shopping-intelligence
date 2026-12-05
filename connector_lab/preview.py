"""Aggregate-only live comparison. Never write receipts or production checkpoints."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
import socket
import sys
import time
from .contracts import Account, Connection, Outcome
from .fixtures import MemoryCheckpoints, MemorySink
from .runner import synchronize
from .walmart_saved_export import WalmartSavedExportAdapter
from .walmart_transport import WalmartTransport

def summarize(sink, adapter, result):
    receipts=list(sink.receipts.values())
    return {
        "outcome":result.outcome.value,
        "saved_export_records":len(adapter.records)+sum(adapter.exclusions.values()),
        "eligible_receipts":len(receipts),
        "product_lines":sum(len(r["items"]) for r in receipts),
        "households":dict(Counter(r["household"] for r in receipts)),
        "exclusions":adapter.exclusions,
        "runner":asdict(result),
        "note":"Saved exporter snapshot only; not proof of current retailer history."
    }

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command",required=True)
    args=parser.parse_args()
    # Refuse to start over an active scheduled sync or orphan listener.
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1",8924))==0:
            print("Port 8924 already occupied. Preview refused.")
            return 2
    try:
        with WalmartTransport(args.command) as transport:
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                if transport.connection()==Connection.CONNECTED:
                    break
                time.sleep(2)
            else:
                print("Exporter not connected. Open its dashboard and retry.")
                return 2
            account=Account("walmart","local-preview","unknown")
            adapter=WalmartSavedExportAdapter(account,transport.connection,transport.export_page)
            sink,cache=MemorySink(),MemoryCheckpoints()
            result=synchronize(account,adapter,sink,cache)
            print(json.dumps(summarize(sink,adapter,result),indent=2))
            if result.outcome not in (Outcome.COMPLETE,Outcome.PARTIAL):
                return 2
            # Replay the same in-memory snapshot without contacting the exporter.
            from .fixtures import FixtureAdapter
            from .contracts import Discovery
            fixture=FixtureAdapter(adapter.records,Discovery(tuple(adapter.records),result.outcome==Outcome.COMPLETE))
            replay=synchronize(account,fixture,sink,cache)
            print(json.dumps({"snapshot_replay":asdict(replay)},indent=2))
            return 0 if result.outcome==Outcome.COMPLETE and not replay.accepted and not replay.failed else 1
    except Exception as exc:
        print("Preview failed:",type(exc).__name__)
        if isinstance(exc, RuntimeError) and str(exc).startswith(("Exporter response failed:","Exporter rejected request:")):
            print(str(exc))
        return 2

if __name__=="__main__":
    sys.exit(main())
