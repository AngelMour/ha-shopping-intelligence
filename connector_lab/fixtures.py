"""Synthetic fixture; deliberately cannot authenticate a real account."""
from copy import deepcopy
from .contracts import Capabilities, Connection

class FixtureAdapter:
    retailer = "walmart"
    capabilities = Capabilities(incremental_discovery=True, itemized_receipts=True)
    def __init__(self, records, discovery, status=Connection.CONNECTED):
        self.records, self.discovery, self.connection = records, discovery, status
    def status(self, account):
        return self.connection
    def begin_authorization(self, account):
        return Connection.UNSUPPORTED
    def discover(self, account):
        return self.discovery
    def receipt(self, account, order_key):
        return deepcopy(self.records[order_key])
    def disconnect(self, account):
        self.connection = Connection.RECONNECT_REQUIRED

class MemoryCheckpoints:
    def __init__(self):
        self.values = {}
    def get(self, account, receipt_id):
        return self.values.get((account.retailer, account.account_key, receipt_id))
    def put(self, account, receipt_id, digest):
        self.values[(account.retailer, account.account_key, receipt_id)] = digest

class MemorySink:
    def __init__(self):
        self.receipts = {}
    def accept(self, receipt):
        key = (receipt["retailer"], receipt["receipt_id"])
        previous = self.receipts.get(key)
        if previous and previous["household"] != receipt["household"]:
            raise ValueError("Conflicting household attribution")
        self.receipts[key] = deepcopy(receipt)
