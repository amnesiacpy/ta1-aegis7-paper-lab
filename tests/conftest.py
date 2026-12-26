import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ta1.audit import AuditLog
from ta1.book import OrderBook
from ta1.calibration import bootstrap_params
from ta1.config import load_calibration_params, load_risk_config, load_strategy_config
from ta1.engine import ExecutionEngine
from ta1.state import RiskState
from ta1.venue import SimVenue


@pytest.fixture(scope="session")
def cfg():
    return load_risk_config(ROOT / "risk_config.json")


@pytest.fixture(scope="session")
def strategy_cfg():
    return load_strategy_config(ROOT / "examples" / "demo_strategy_config.json")


@pytest.fixture(scope="session")
def calib(cfg):
    return bootstrap_params(cfg, generated_utc="2026-12-24T00:00:00Z")


def make_book(bid=99.99, ask=100.01, size=1000.0):
    return OrderBook([(bid, size)], [(ask, size)])


def make_state(cfg, equity=10_000.0, regime="quiet-range"):
    st = RiskState.from_config(cfg)
    st.equity = float(equity)
    st.day_start_equity = float(equity)
    st.day_peak = float(equity)
    for p in cfg.universe:
        st.regimes[p] = regime
        st.data_quality[p] = True
        st.listing_ages[p] = 10_000
    return st


@pytest.fixture
def book():
    return make_book()


@pytest.fixture
def make_engine(cfg, calib, tmp_path):
    def _make(*, equity=10_000.0, plan=None, stop_limit_to_held=True, name="audit.jsonl",
              state=None, calib_override=None, run_id=None, audit=None, checkpoint_path=None):
        st = state or make_state(cfg, equity=equity)
        sim = SimVenue(cfg, {p: make_book() for p in cfg.universe},
                       entry_fill_plan=list(plan or [1.0]), stop_limit_to_held=stop_limit_to_held)
        audit = audit or AuditLog(tmp_path / name)
        eng = ExecutionEngine(cfg, calib_override or calib, st, audit, sim, sleep=lambda _s: None,
                              run_id=run_id, checkpoint_path=checkpoint_path)
        return eng, sim, st, audit
    return _make
