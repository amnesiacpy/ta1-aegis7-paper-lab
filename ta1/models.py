"""Core data types and the order state machine for TA-1 v4."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    LIMIT_GTC = "limit_limit_gtc"
    STOP_LIMIT_GTC = "stop_limit_stop_limit_gtc"
    MARKET_IOC = "market_market_ioc"
    SOR_IOC = "sor_limit_ioc"
    LIMIT_FOK = "limit_limit_fok"


class OrderState(str, Enum):
    CREATED = "CREATED"
    VALIDATED = "VALIDATED"
    SUBMITTED = "SUBMITTED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    WORKING = "WORKING"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"
    RECONCILING = "RECONCILING"


TERMINAL_STATES = {OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED}
UNRESOLVED_STATES = {OrderState.UNKNOWN, OrderState.RECONCILING}

# Permitted transitions. Unknown -> RECONCILING must be resolved from the venue;
# no path goes from UNKNOWN back to a new submission.
ALLOWED_TRANSITIONS: dict[OrderState, set[OrderState]] = {
    OrderState.CREATED: {OrderState.VALIDATED, OrderState.REJECTED},
    OrderState.VALIDATED: {OrderState.SUBMITTED, OrderState.REJECTED},
    OrderState.SUBMITTED: {OrderState.ACKNOWLEDGED, OrderState.REJECTED, OrderState.UNKNOWN},
    OrderState.ACKNOWLEDGED: {OrderState.WORKING, OrderState.REJECTED, OrderState.CANCELLED},
    OrderState.WORKING: {OrderState.PARTIAL, OrderState.FILLED, OrderState.CANCEL_PENDING},
    OrderState.PARTIAL: {OrderState.WORKING, OrderState.FILLED, OrderState.CANCEL_PENDING},
    OrderState.CANCEL_PENDING: {OrderState.CANCELLED, OrderState.PARTIAL, OrderState.FILLED},
    OrderState.UNKNOWN: {OrderState.RECONCILING},
    OrderState.RECONCILING: {
        OrderState.WORKING, OrderState.PARTIAL, OrderState.FILLED,
        OrderState.CANCELLED, OrderState.REJECTED,
    },
}


class InvalidOrderTransition(RuntimeError):
    """Raised when a caller attempts an illegal order-state transition."""


@dataclass
class Order:
    client_id: str
    pair: str
    side: Side
    qty: float
    order_type: OrderType = OrderType.LIMIT_GTC
    price: Optional[float] = None
    stop_price: Optional[float] = None
    limit_price: Optional[float] = None
    post_only: bool = False
    role: str = "entry"  # entry | stop | exit
    state: OrderState = OrderState.CREATED
    order_id: Optional[str] = None
    filled_qty: float = 0.0
    avg_fill_price: Optional[float] = None
    t_send: Optional[float] = None
    t_ack: Optional[float] = None
    t_fill: Optional[float] = None
    created_ts: float = field(default_factory=time.time)
    slice_index: int = 0
    intent_seq: int = 0
    reduce_only: bool = False

    def transition(self, new_state: OrderState, *, at: Optional[float] = None) -> None:
        if new_state == self.state:
            return
        allowed = ALLOWED_TRANSITIONS.get(self.state, set())
        if new_state not in allowed:
            raise InvalidOrderTransition(f"{self.client_id}: {self.state.value} -> {new_state.value}")
        self.state = new_state
        if at is not None:
            if new_state == OrderState.SUBMITTED:
                self.t_send = at
            elif new_state in (OrderState.ACKNOWLEDGED, OrderState.WORKING):
                self.t_ack = self.t_ack or at
            elif new_state == OrderState.FILLED:
                self.t_fill = at

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def remaining_qty(self) -> float:
        return max(0.0, self.qty - self.filled_qty)

    @property
    def notional(self) -> float:
        px = self.price if self.price is not None else 0.0
        return self.qty * px


@dataclass
class Position:
    pair: str
    qty: float
    avg_entry: float
    stop_price: Optional[float] = None
    stop_order_id: Optional[str] = None
    stop_client_id: Optional[str] = None
    stop_qty: float = 0.0
    stop_filled_qty: float = 0.0
    stop_state: str = "NONE"  # NONE | SUBMITTED | ACKNOWLEDGED | ACTIVE | TRIGGERED | EXIT_SUBMITTED | EXIT_FILLED | CLOSED
    stop_triggered_ts: Optional[float] = None
    planned_qty: float = 0.0
    intent_seq: int = 0
    opened_ts: float = field(default_factory=time.time)
    exit_confirmed: bool = False
    exit_avg_price: Optional[float] = None
    exit_ts: Optional[float] = None
    entry_equity: float = 0.0
    risk_amount: float = 0.0

    def notional(self, mark: float) -> float:
        return self.qty * mark


@dataclass
class PreviewResult:
    fee_bps: float
    fee_usd: float
    est_slippage_bps: float
    est_slippage_usd: float
    est_total_cost_usd: float


@dataclass
class OrderAck:
    order_id: Optional[str]
    state: OrderState
    error: Optional[str] = None
    raw: Optional[dict[str, Any]] = None
