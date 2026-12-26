import copy
import json

import pytest

from ta1.audit import AuditLog
from ta1.config import RiskConfig
from ta1.engine import ExecutionEngine
from ta1.recovery import recover_engine
from ta1.state import RiskState
from ta1.venue import SimVenue
from tests.conftest import make_book, make_state


def _fresh_engine(cfg, calib, tmp_path, *, equity=1000.0, plan=None):
    audit = AuditLog(tmp_path / "audit.jsonl")
    st = make_state(cfg, equity=equity)
    sim = SimVenue(cfg, {p: make_book() for p in cfg.universe}, entry_fill_plan=list(plan or [1.0]),
                   stop_limit_to_held=True)
    cp = tmp_path / "checkpoint.json"
    eng = ExecutionEngine(cfg, calib, st, audit, sim, sleep=lambda _: None,
                          checkpoint_path=str(cp))
    return eng, sim, st, audit, cp


def test_recovery_reconstructs_position_and_stop_then_resumes(cfg, calib, tmp_path):
    eng, sim, st, audit, cp = _fresh_engine(cfg, calib, tmp_path)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and cp.exists()
    old_stop = st.positions["BTC-USD"].stop_client_id
    # Simulate process loss: no engine reference; same venue/audit/checkpoint.
    new_state = RiskState.from_config(cfg)
    cp2 = tmp_path / "checkpoint-recovered.json"
    eng2, rep = recover_engine(cfg, calib, audit, sim, cp, operator_resume=False,
                               checkpoint_out=cp2, state=new_state)
    assert rep.ok is True and rep.resumed is False
    assert eng2.state.halted is True
    assert rep.positions_reconstructed == 1
    pos2 = eng2.state.positions["BTC-USD"]
    assert pos2.qty == pytest.approx(0.4) and pos2.stop_price == 99.0
    assert pos2.stop_client_id == old_stop
    assert pos2.stop_state == "ACTIVE"
    # Operator gives explicit resume.
    eng3, rep3 = recover_engine(cfg, calib, audit, sim, cp2, operator_resume=True,
                                checkpoint_out=cp2, state=RiskState.from_config(cfg))
    assert rep3.ok is True and rep3.resumed is True
    assert eng3.state.halted is False
    # The recovered engine can now manage the existing stop and close the position.
    sim.trigger_stop("BTC-USD")
    assert eng3.poll_position_exits() == 1
    assert "BTC-USD" not in eng3.state.positions
    report = eng3.end_session()
    assert report["reconciled"] is True
    assert audit.verify() == (True, [])
    assert any(r["action"] == "recovery_resumed" for r in audit.records())


def test_recovery_refuses_unresolved_unknown_order(cfg, calib, tmp_path):
    eng, sim, st, audit, cp = _fresh_engine(cfg, calib, tmp_path)
    def boom(*a, **k):
        raise TimeoutError("ambiguous submit before crash")
    sim.place_post_only = boom
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert r.status == "unknown"
    assert cp.exists()
    eng2, rep = recover_engine(cfg, calib, audit, sim, cp, operator_resume=True,
                               checkpoint_out=tmp_path / "cp2.json", state=RiskState.from_config(cfg))
    assert rep.ok is False and rep.resumed is False
    assert eng2.state.halted is True
    assert any("pending UNKNOWN" in x for x in rep.issues)
    assert len(eng2.state.pending_entries) == 1  # not dropped or released
    assert any(r["action"] == "recovery" and r["result"] == "blocked" for r in audit.records())


def test_recovery_replaces_missing_stop_at_same_price(cfg, calib, tmp_path):
    eng, sim, st, audit, cp = _fresh_engine(cfg, calib, tmp_path)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    old_cid = pos.stop_client_id
    sim.cancel_order(client_id=old_cid)  # stop vanished while process was down
    eng2, rep = recover_engine(cfg, calib, audit, sim, cp, operator_resume=True,
                               checkpoint_out=tmp_path / "cp2.json", state=RiskState.from_config(cfg))
    assert rep.ok is True and rep.resumed is True
    assert rep.stops_repaired == 1
    newpos = eng2.state.positions["BTC-USD"]
    assert newpos.stop_state == "ACTIVE" and newpos.stop_price == 99.0
    assert newpos.stop_client_id != old_cid
    newv = sim.get_order(newpos.stop_client_id)
    assert newv is not None and newv.state.value == "WORKING" and newv.raw["stop_price"] == 99.0
    assert any("re-placing at same price" in w for w in rep.warnings)
    sim.trigger_stop("BTC-USD")
    assert eng2.poll_position_exits() == 1
    assert "BTC-USD" not in eng2.state.positions


def test_recovery_refuses_config_mismatch(cfg, calib, tmp_path):
    eng, sim, st, audit, cp = _fresh_engine(cfg, calib, tmp_path)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    data = dict(cfg.data); data["max_position_pct"] = 9.0
    cfg2 = RiskConfig(data)
    eng2, rep = recover_engine(cfg2, calib, audit, sim, cp, operator_resume=True,
                               checkpoint_out=tmp_path / "cp2.json", state=RiskState.from_config(cfg2))
    assert rep.ok is False and rep.resumed is False and eng2.state.halted is True
    assert any("config hash" in x for x in rep.issues)


def test_recovery_refuses_balance_mismatch(cfg, calib, tmp_path):
    eng, sim, st, audit, cp = _fresh_engine(cfg, calib, tmp_path)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    sim.held["BTC-USD"] = 0.5  # unexplained extra inventory at venue
    eng2, rep = recover_engine(cfg, calib, audit, sim, cp, operator_resume=True,
                               checkpoint_out=tmp_path / "cp2.json", state=RiskState.from_config(cfg))
    assert rep.ok is False and rep.resumed is False and eng2.state.halted is True
    assert any("balance mismatch" in x for x in rep.issues)
