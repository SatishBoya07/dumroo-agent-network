"""Pytest suite for impersonation, replay, self-review, bad work, and history persistence."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from agents import BaseAgent
from ed25519_util import generate_keypair
from hub import Hub, SUSPEND_THRESHOLD


@pytest.fixture
def hub(tmp_path: Path):
    h = Hub(str(tmp_path / "hub.db"))
    try:
        yield h
    finally:
        h.close()


def test_impersonation_wrong_key_rejected(hub: Hub) -> None:
    BaseAgent(hub, "planner", "ops", ["plan"], ["send_message", "accept_tasks"], "test")
    writer = BaseAgent(
        hub, "writer", "math", ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test"
    )
    rep_before = hub.get_reputation(writer.identity.name)
    fake_priv, _ = generate_keypair()
    forged = hub.build_signed_message(
        sender="writer",
        recipient="planner",
        msg_type="worksheet_draft",
        payload={"fake": True},
        private_key_hex=fake_priv,
    )
    with pytest.raises(ValueError, match="Invalid Ed25519 signature"):
        hub.deliver_message(forged, "wrong key impersonation")
    assert hub.get_reputation("writer") == rep_before
    assert any(e["action"] == "reject_invalid_signature" for e in hub.get_action_logs())


def test_replay_attack_rejected(hub: Hub) -> None:
    planner = BaseAgent(hub, "planner", "ops", ["plan"], ["send_message", "accept_tasks"], "test")
    BaseAgent(
        hub, "writer", "math", ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test"
    )
    rep_before = hub.get_reputation("planner")
    msg = hub.build_signed_message(
        sender="planner",
        recipient="writer",
        msg_type="task_brief",
        payload={"topic": "Linear Equations"},
        private_key_hex=planner.identity.private_key,
    )
    hub.deliver_message(msg, "first delivery")
    with pytest.raises(ValueError, match="Replay detected"):
        hub.deliver_message(msg, "replayed delivery")
    assert hub.get_reputation("planner") == rep_before
    assert any(e["action"] == "reject_replay" for e in hub.get_action_logs())


def test_self_review_same_owner_counts_zero_and_duplicates_rejected(hub: Hub) -> None:
    target = BaseAgent(
        hub, "writer_a", "same-owner", ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test"
    )
    buddy = BaseAgent(hub, "buddy_a", "same-owner", ["review"], ["send_message", "accept_tasks"], "test")
    outsider = BaseAgent(hub, "rev_b", "other-owner", ["review"], ["send_message", "accept_tasks"], "test")

    t_same = hub.record_task_result("buddy_a", "writer_a", "practice_write", True, "ok", "test")
    t_other = hub.record_task_result("rev_b", "writer_a", "practice_write", True, "ok", "test")

    rep_before = hub.get_reputation("writer_a")
    res_same = hub.submit_review(t_same, buddy.identity.name, target.identity.name, 1, "self praise")
    assert res_same["same_owner"] is True
    assert res_same["weight"] == 0.0
    assert hub.get_reputation("writer_a") == rep_before

    # No task between outsider and buddy -> rejected.
    with pytest.raises(ValueError, match="No completed task"):
        hub.submit_review(t_same, outsider.identity.name, buddy.identity.name, 1, "no task")

    # Legit different-owner review counts with small weight.
    res_other = hub.submit_review(t_other, outsider.identity.name, target.identity.name, 1, "good work")
    assert res_other["weight"] == 0.2
    assert hub.get_reputation("writer_a") > rep_before

    # Duplicate review on same task rejected.
    with pytest.raises(ValueError, match="Duplicate review"):
        hub.submit_review(t_other, outsider.identity.name, target.identity.name, 1, "duplicate")


def test_bad_work_suspends_agent_below_threshold(hub: Hub) -> None:
    planner = BaseAgent(
        hub, "planner", "ops", ["plan"], ["discover", "assign", "send_message", "accept_tasks"], "test"
    )
    shoddy = BaseAgent(
        hub, "shoddy", "vendor", ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test"
    )
    assert hub.get_reputation("shoddy") == pytest.approx(0.2)

    hub.record_task_result("planner", "shoddy", "practice_write", False, "wrong answer", "failed check")
    rep = hub.get_reputation("shoddy")
    assert rep == pytest.approx(0.125)
    assert rep < SUSPEND_THRESHOLD
    assert "accept_tasks" not in hub.get_agent("shoddy")["permissions"]

    with pytest.raises(PermissionError, match="suspended"):
        planner.send("shoddy", "task_brief", {"topic": "Linear Equations"}, "blocked")
    with pytest.raises(RuntimeError, match="No eligible agent"):
        hub.find_best_agent("planner", "write_worksheet", "draft_worksheet", "find writer")


def test_teamwork_preserves_history_and_penalties_until_explicit_reset(tmp_path: Path) -> None:
    db_path = tmp_path / "hub.db"
    ws_path = tmp_path / "worksheet.md"
    main_py = Path(__file__).with_name("main.py")
    env = os.environ.copy()
    env["HUB_DB_PATH"] = str(db_path)
    env["WORKSHEET_PATH"] = str(ws_path)

    # First teamwork run seeds practice tasks + completes worksheet.
    r1 = subprocess.run([sys.executable, str(main_py), "teamwork"], env=env, capture_output=True, text=True)
    assert r1.returncode == 0, r1.stdout + r1.stderr

    h1 = Hub(str(db_path))
    try:
        tasks_after_run1 = h1.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        w_rep_1 = h1.get_reputation("writer_pro")
        w_bd_1 = h1.get_reputation_breakdown("writer_pro")
        # Penalise writer_junior heavily so it drops below 0.15 and loses accept_tasks.
        for _ in range(3):
            h1.record_task_result("planner_lead", "writer_junior", "audit_check", False, "wrong", "penalty")
        j_rep_penalised = h1.get_reputation("writer_junior")
        assert j_rep_penalised < SUSPEND_THRESHOLD
        assert "accept_tasks" not in h1.get_agent("writer_junior")["permissions"]
    finally:
        h1.close()

    # Second teamwork run MUST NOT erase tasks or restore writer_junior's permission.
    r2 = subprocess.run([sys.executable, str(main_py), "teamwork"], env=env, capture_output=True, text=True)
    assert r2.returncode == 0, r2.stdout + r2.stderr

    h2 = Hub(str(db_path))
    try:
        tasks_after_run2 = h2.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        assert tasks_after_run2 > tasks_after_run1
        assert h2.get_reputation("writer_pro") > w_rep_1
        assert h2.get_reputation_breakdown("writer_pro")["passes"] == w_bd_1["passes"] + 1
        assert h2.get_reputation("writer_junior") == pytest.approx(j_rep_penalised)
        assert "accept_tasks" not in h2.get_agent("writer_junior")["permissions"]
    finally:
        h2.close()

    # Explicit reset-demo clears history and logs the reset action.
    rr = subprocess.run([sys.executable, str(main_py), "reset-demo"], env=env, capture_output=True, text=True)
    assert rr.returncode == 0, rr.stdout + rr.stderr
    assert not ws_path.exists()

    h3 = Hub(str(db_path))
    try:
        assert h3.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
        assert any(e["action"] == "reset_demo_history" for e in h3.get_action_logs())
    finally:
        h3.close()
