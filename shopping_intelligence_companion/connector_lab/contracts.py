"""Experimental retailer adapter contract. No network or credential handling."""
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Mapping, Any

class Connection(str, Enum):
    CONNECTED = "connected"
    RECONNECT_REQUIRED = "reconnect_required"
    UNSUPPORTED = "unsupported"
    TRANSIENT_ERROR = "transient_error"

class Outcome(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    RECONNECT_REQUIRED = "reconnect_required"
    UNSUPPORTED = "unsupported"
    TRANSIENT_ERROR = "transient_error"

@dataclass(frozen=True)
class Account:
    retailer: str
    account_key: str
    household: str
    def __post_init__(self):
        if not self.retailer or not self.account_key or self.household not in ("tulsa", "rexburg", "unknown"):
            raise ValueError("Invalid account")

@dataclass(frozen=True)
class Capabilities:
    interactive_auth: bool = False
    incremental_discovery: bool = False
    itemized_receipts: bool = False

@dataclass(frozen=True)
class Discovery:
    order_keys: tuple[str, ...]
    complete: bool

class Adapter(Protocol):
    retailer: str
    capabilities: Capabilities
    def status(self, account: Account) -> Connection: ...
    def begin_authorization(self, account: Account) -> Connection: ...
    def discover(self, account: Account) -> Discovery: ...
    def receipt(self, account: Account, order_key: str) -> Mapping[str, Any]: ...
    def disconnect(self, account: Account) -> None: ...

class Sink(Protocol):
    def accept(self, receipt: Mapping[str, Any]) -> None:
        """Return only after durable acceptance, otherwise raise."""
        ...

class Checkpoints(Protocol):
    def get(self, account: Account, receipt_id: str) -> str | None: ...
    def put(self, account: Account, receipt_id: str, digest: str) -> None: ...
