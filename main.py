"""CLI entry point for the multi-agent Hub and security demos.

Usage:
    python main.py teamwork
    python main.py teamwork-slow
    python main.py impersonation
    python main.py fake-reviews
    python main.py bad-work
    python main.py collusion
    python main.py reset-demo
"""

from contextlib import contextmanager
from fractions import Fraction
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import Iterator

from agents import (
    BaseAgent,
    CheckerAgent,
    PlannerAgent,
    WriterAgent,
    format_fraction,
    solve_linear_equation,
)
from ed25519_util import generate_keypair
from hub import AgentStoppedError, Hub, SUSPEND_THRESHOLD

DB_PATH = Path(os.environ.get("HUB_DB_PATH", "hub.db"))
WORKSHEET_PATH = Path(os.environ.get("WORKSHEET_PATH", "worksheet.md"))


@contextmanager
def _isolated_demo_hub() -> Iterator[Hub]:
    """Run attack demos in a temporary database so hub.db history is never erased."""
    with tempfile.TemporaryDirectory() as tmpdir:
        hub = Hub(str(Path(tmpdir) / "demo.db"))
        try:
            yield hub
        finally:
            hub.close()


def _run_practice_task(
    hub: Hub,
    requester: BaseAgent,
    worker: BaseAgent,
    task_type: str,
    equation: str,
    submitted_answer: str,
) -> int:
    """Execute one real hub-verified practice task with signed messages and logging."""
    requester.send(
        recipient=worker.identity.name,
        msg_type="practice_task",
        payload={"task_type": task_type, "equation": equation},
        reason=(
            f"Sending practice task ({equation}) to build real reputation history "
            f"for '{worker.identity.name}'."
        ),
    )
    worker.send(
        recipient=requester.identity.name,
        msg_type="practice_submission",
        payload={"equation": equation, "answer": submitted_answer},
        reason=f"Submitting solved answer '{submitted_answer}' for practice equation '{equation}'.",
    )
    expected_x, lhs_val, rhs_val = solve_linear_equation(equation)
    passed = (Fraction(submitted_answer) == expected_x) and (lhs_val == rhs_val)
    return hub.record_task_result(
        requester=requester.identity.name,
        worker=worker.identity.name,
        task_type=task_type,
        passed=passed,
        summary=f"{equation} -> submitted={submitted_answer}, expected={format_fraction(expected_x)}",
        reason=(
            f"Practice {task_type} {'passed' if passed else 'failed'}: "
            f"hub independently solved '{equation}' -> x = {format_fraction(expected_x)} "
            f"(submitted '{submitted_answer}')."
        ),
    )


def _setup_team_agents(
    hub: Hub,
) -> tuple[PlannerAgent, dict[str, WriterAgent], dict[str, CheckerAgent], BaseAgent]:
    """Register team agents on first run, or refresh keys without erasing history/penalties."""
    planner = PlannerAgent(
        hub=hub,
        name="planner_lead",
        owner="curriculum-office",
        skills=["plan", "coordinate"],
        permissions=["discover", "assign", "send_message", "accept_tasks"],
        registration_reason="Coordinator responsible for discovering partners and approving the final worksheet.",
        replace=True,
    )
    writers = {
        "writer_pro": WriterAgent(
            hub=hub,
            name="writer_pro",
            owner="math-dept",
            skills=["write_worksheet", "linear_equations"],
            permissions=["read_brief", "draft_worksheet", "send_message", "accept_tasks"],
            registration_reason="Math worksheet writer with full drafting permission.",
            replace=True,
        ),
        "writer_junior": WriterAgent(
            hub=hub,
            name="writer_junior",
            owner="math-club",
            skills=["write_worksheet", "linear_equations"],
            permissions=["read_brief", "draft_worksheet", "send_message", "accept_tasks"],
            registration_reason="Junior math writer.",
            replace=True,
        ),
    }
    # Guest reviewer: lacks 'draft_worksheet', so must never be picked as writer.
    writer_restricted = BaseAgent(
        hub=hub,
        name="writer_restricted",
        owner="guest-team",
        skills=["write_worksheet", "linear_equations"],
        permissions=["read_brief", "send_message", "accept_tasks"],
        registration_reason="Guest reviewer without 'draft_worksheet' permission.",
        replace=True,
    )
    checkers = {
        "checker_senior": CheckerAgent(
            hub=hub,
            name="checker_senior",
            owner="qa-dept",
            skills=["verify_math", "linear_equations"],
            permissions=["read_worksheet", "verify_answers", "send_message", "accept_tasks"],
            registration_reason="Math verifier agent.",
            replace=True,
        ),
        "checker_backup": CheckerAgent(
            hub=hub,
            name="checker_backup",
            owner="qa-dept",
            skills=["verify_math", "linear_equations"],
            permissions=["read_worksheet", "verify_answers", "send_message", "accept_tasks"],
            registration_reason="Backup math verifier agent.",
            replace=True,
        ),
    }
    return planner, writers, checkers, writer_restricted


def _pause_checking_stops(hub: Hub, seconds: float, agents_to_watch: list[str], step: str) -> None:
    """Sleep in short slices so cross-process stop flags interrupt quickly."""
    elapsed = 0.0
    while elapsed < seconds:
        for name in agents_to_watch:
            hub.assert_not_stopped(name, f"slow teamwork step '{step}'")
        time.sleep(min(0.2, seconds - elapsed))
        elapsed += 0.2


def _check_can_start(hub: Hub, writers: list[str], checkers: list[str]) -> str | None:
    """Return a clear human-readable reason if stopped agents prevent starting."""
    if hub.is_stopped("planner_lead"):
        return (
            "CANNOT START: 'planner_lead' is currently STOPPED. "
            "Resume it in the dashboard (or click 'Resume All') and try again."
        )
    active_writers = [name for name in writers if not hub.is_stopped(name)]
    if not active_writers:
        return (
            f"CANNOT START: All writer agents ({', '.join(writers)}) are STOPPED. "
            "Resume at least one writer (or click 'Resume All') and try again."
        )
    active_checkers = [name for name in checkers if not hub.is_stopped(name)]
    if not active_checkers:
        return (
            f"CANNOT START: All checker agents ({', '.join(checkers)}) are STOPPED. "
            "Resume at least one checker (or click 'Resume All') and try again."
        )
    return None


def _seed_initial_practice_history(
    hub: Hub,
    planner: PlannerAgent,
    writers: dict[str, WriterAgent],
    checkers: dict[str, CheckerAgent],
    restricted: BaseAgent,
) -> None:
    """Create initial history ONCE using real hub-verified practice tasks (no hardcoded scores)."""
    _run_practice_task(hub, planner, writers["writer_pro"], "practice_write", "2x + 4 = 10", "3")
    _run_practice_task(hub, planner, writers["writer_pro"], "practice_write", "3x - 5 = 16", "7")
    _run_practice_task(hub, planner, writers["writer_pro"], "practice_write", "5x + 1 = 21", "4")

    # writer_junior passes 1 then fails 1 -> stays >= 0.15, lower than writer_pro.
    _run_practice_task(hub, planner, writers["writer_junior"], "practice_write", "x + 5 = 9", "4")
    _run_practice_task(hub, planner, writers["writer_junior"], "practice_write", "2x - 3 = 7", "9")

    # writer_restricted earns the highest reputation on read-only checks,
    # proving the Planner still skips it for lacking 'draft_worksheet'.
    _run_practice_task(hub, planner, restricted, "practice_read", "x + 2 = 6", "4")
    _run_practice_task(hub, planner, restricted, "practice_read", "x - 3 = 2", "5")
    _run_practice_task(hub, planner, restricted, "practice_read", "3x = 12", "4")
    _run_practice_task(hub, planner, restricted, "practice_read", "4x = 20", "5")

    # Verifier practice tasks.
    _run_practice_task(hub, planner, checkers["checker_senior"], "practice_verify", "6x - 2 = 16", "3")
    _run_practice_task(hub, planner, checkers["checker_senior"], "practice_verify", "2(x + 3) = 14", "4")
    _run_practice_task(hub, planner, checkers["checker_senior"], "practice_verify", "x/2 + 4 = 9", "10")
    _run_practice_task(hub, planner, checkers["checker_backup"], "practice_verify", "x + 7 = 12", "5")


def _execute_teamwork(hub: Hub, step_delay: float = 0.0) -> int:
    mode = "slow teamwork (2s/step)" if step_delay > 0 else "teamwork"
    hub.log_action(
        actor="system",
        action="start_teamwork",
        reason=f"Running {mode} while preserving all existing task, review, and reputation history.",
    )
    planner, writers, checkers, restricted = _setup_team_agents(hub)

    blocked_msg = _check_can_start(hub, list(writers), list(checkers))
    if blocked_msg:
        hub.log_action(actor="system", action="task_start_blocked_stopped", reason=blocked_msg)
        print(blocked_msg)
        return 2

    watched = [planner.identity.name]

    def pause(step_name: str) -> None:
        if step_delay > 0:
            _pause_checking_stops(hub, step_delay, watched, step_name)

    try:
        task_count = hub.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        if task_count == 0:
            pause("practice history setup")
            _seed_initial_practice_history(hub, planner, writers, checkers, restricted)
        else:
            hub.log_action(
                actor="system",
                action="reuse_existing_history",
                reason=f"Preserved {task_count} existing task record(s); skipped practice seeding.",
            )

        pause("discover partners")

        # Planner discovers partners automatically by skill, permission, and computed reputation.
        chosen_writer_info = hub.find_best_agent(
            requester=planner.identity.name,
            required_skill="write_worksheet",
            required_permission="draft_worksheet",
            reason="Need a qualified, permitted writer to draft the Class 8 worksheet.",
        )
        chosen_checker_info = hub.find_best_agent(
            requester=planner.identity.name,
            required_skill="verify_math",
            required_permission="verify_answers",
            reason="Need an independent verifier to solve every equation.",
        )

        writer = writers[chosen_writer_info["name"]]
        checker = checkers[chosen_checker_info["name"]]
        watched.extend([writer.identity.name, checker.identity.name])

        pre_reps = {
            name: (hub.get_reputation(name), hub.get_reputation_breakdown(name))
            for name in ("writer_restricted", "writer_pro", "writer_junior", "checker_senior", "checker_backup")
        }

        pause("assign task brief")
        brief = {"topic": "Linear Equations in One Variable", "num_questions": 8}
        planner.send(
            recipient=writer.identity.name,
            msg_type="task_brief",
            payload=brief,
            reason="Assigning worksheet drafting task to highest-reputation eligible writer.",
        )

        pause("draft worksheet")
        worksheet = writer.draft_worksheet(brief["topic"], brief["num_questions"])
        writer.send(
            recipient=planner.identity.name,
            msg_type="worksheet_draft",
            payload=worksheet,
            reason="Submitting drafted Class 8 linear equations worksheet.",
        )

        pause("request independent check")
        planner.send(
            recipient=checker.identity.name,
            msg_type="check_request",
            payload=worksheet,
            reason="Requesting independent verification of every question.",
        )

        pause("independent verification")
        report = checker.check_worksheet(worksheet)
        checker.send(
            recipient=planner.identity.name,
            msg_type="check_report",
            payload=report,
            reason="Returning independent verification results to Planner.",
        )

        if not report["all_passed"]:
            hub.record_task_result(
                planner.identity.name,
                writer.identity.name,
                "worksheet",
                False,
                "Draft failed independent verification.",
                "Worksheet draft had incorrect answers.",
            )
            print("ERROR: Worksheet failed verification.")
            return 1

        pause("accept results and save worksheet")
        hub.record_task_result(
            planner.identity.name,
            writer.identity.name,
            "worksheet",
            True,
            "All 8 questions passed independent check.",
            "Recorded completed Class 8 worksheet task for writer.",
        )
        hub.record_task_result(
            planner.identity.name,
            checker.identity.name,
            "worksheet_check",
            True,
            "Independently solved and verified all 8 equations.",
            "Recorded completed verification task for checker.",
        )

        markdown = planner.format_markdown(
            worksheet=worksheet,
            report=report,
            writer_name=writer.identity.name,
            checker_name=checker.identity.name,
            writer_rep=hub.get_reputation(writer.identity.name),
            checker_rep=hub.get_reputation(checker.identity.name),
        )
        WORKSHEET_PATH.write_text(markdown, encoding="utf-8")
        hub.log_action(
            actor=planner.identity.name,
            action="approve_and_save_worksheet",
            reason="All questions passed independent verification; saved worksheet.md.",
            details={"output_file": str(WORKSHEET_PATH)},
        )

        valid_msgs, total_msgs = hub.verify_all_messages()
        print("=== Dumroo AI Multi-Agent Teamwork ===")
        print(f"Database: {DB_PATH} | Worksheet: {WORKSHEET_PATH}")
        print(f"Stored Messages (current run keys checked): {valid_msgs}/{total_msgs} verified")
        print("\n--- History-Based Reputations (Before Teamwork Selection) ---")
        for name in ("writer_restricted", "writer_pro", "writer_junior", "checker_senior", "checker_backup"):
            rep, bd = pre_reps[name]
            tag = "  <-- CHOSEN" if name in (writer.identity.name, checker.identity.name) else ""
            note = " (no draft_worksheet)" if name == "writer_restricted" else ""
            print(f"  {name:18s}{note:21s} {rep:.4f} ({bd['passes']}p/{bd['fails']}f){tag}")

        print("\n--- Post-Teamwork Reputations ---")
        w_bd = hub.get_reputation_breakdown(writer.identity.name)
        c_bd = hub.get_reputation_breakdown(checker.identity.name)
        print(f"  {writer.identity.name}: {hub.get_reputation(writer.identity.name):.4f} ({w_bd['passes']}p/{w_bd['fails']}f)")
        print(f"  {checker.identity.name}: {hub.get_reputation(checker.identity.name):.4f} ({c_bd['passes']}p/{c_bd['fails']}f)")

        print("\n--- Verification Summary ---")
        for r in report["results"]:
            state = "PASS" if r["passed"] else "FAIL"
            print(
                f"Q{r['id']}: {r['equation']:22s} | writer={r['writer_answer']} "
                f"| checker={r['independent_answer']} | {r['lhs_check']}={r['rhs_check']} | {state}"
            )
        print(f"\nTotal logged actions in hub.db: {len(hub.get_action_logs())}")
        return 0
    except AgentStoppedError as exc:
        hub.log_action(actor="system", action="teamwork_stopped_midway", reason=str(exc))
        print(f"STOPPED MIDWAY: {exc}")
        return 2
    except RuntimeError as exc:
        hub.log_action(actor="system", action="teamwork_no_eligible_agent", reason=str(exc))
        print(f"CANNOT COMPLETE: {exc}")
        return 2


def run_teamwork() -> int:
    hub = Hub(str(DB_PATH))
    try:
        return _execute_teamwork(hub, step_delay=0.0)
    finally:
        hub.close()


def run_teamwork_slow() -> int:
    hub = Hub(str(DB_PATH))
    try:
        return _execute_teamwork(hub, step_delay=2.0)
    finally:
        hub.close()


def run_reset_demo() -> int:
    """Explicit, logged demo reset command (never called automatically by teamwork)."""
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{DB_PATH}{suffix}")
        if p.exists():
            p.unlink()
    if WORKSHEET_PATH.exists():
        WORKSHEET_PATH.unlink()

    hub = Hub(str(DB_PATH))
    try:
        hub.log_action(
            actor="operator",
            action="reset_demo_history",
            reason="User ran explicit `python main.py reset-demo` command; all history and stop flags cleared.",
        )
    finally:
        hub.close()

    print(f"RESET COMPLETE: Cleared {DB_PATH} and {WORKSHEET_PATH}, and logged reset_demo_history.")
    return 0


def run_impersonation() -> int:
    with _isolated_demo_hub() as hub:
        print("=== Demo: Impersonation & Replay Attack (isolated temp DB) ===")
        planner = BaseAgent(
            hub, "planner_lead", "curriculum-office",
            ["plan"], ["send_message", "accept_tasks"], "Coordinator.",
        )
        writer = BaseAgent(
            hub, "writer_pro", "math-dept",
            ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "Legit writer.",
        )

        # Attempt 1: Sign a message claiming to be writer_pro with a WRONG private key.
        rep_before = hub.get_reputation(writer.identity.name)
        fake_priv, _ = generate_keypair()
        print("\n[Attempt 1] What was tried:")
        print("  Impostor generated a different Ed25519 key and signed a message claiming sender='writer_pro'.")
        forged = hub.build_signed_message(
            sender="writer_pro",
            recipient="planner_lead",
            msg_type="worksheet_draft",
            payload={"fake": True},
            private_key_hex=fake_priv,
        )
        try:
            hub.deliver_message(forged, "Attempted impersonation with wrong key.")
            print("  Hub response: UNEXPECTEDLY ACCEPTED")
            return 1
        except ValueError as exc:
            print(f"  Hub response: REJECTED -> {exc}")
        rep_after = hub.get_reputation(writer.identity.name)
        print(f"  Reputation of writer_pro: {rep_before:.4f} -> {rep_after:.4f}")

        # Attempt 2: Capture a valid message and replay it with the same nonce.
        rep_before = hub.get_reputation(planner.identity.name)
        real_msg = hub.build_signed_message(
            sender="planner_lead",
            recipient="writer_pro",
            msg_type="task_brief",
            payload={"topic": "Linear Equations"},
            private_key_hex=planner.identity.private_key,
        )
        hub.deliver_message(real_msg, "Original valid message from planner_lead.")
        print("\n[Attempt 2] What was tried:")
        print(f"  Attacker replayed planner_lead's already-delivered message with nonce {real_msg['nonce'][:12]}...")
        try:
            hub.deliver_message(real_msg, "Replayed message with used nonce.")
            print("  Hub response: UNEXPECTEDLY ACCEPTED")
            return 1
        except ValueError as exc:
            print(f"  Hub response: REJECTED -> {exc}")
        rep_after = hub.get_reputation(planner.identity.name)
        print(f"  Reputation of planner_lead: {rep_before:.4f} -> {rep_after:.4f}")
        return 0


def run_fake_reviews() -> int:
    with _isolated_demo_hub() as hub:
        print("=== Demo: Fake Reviews Protection (isolated temp DB) ===")
        target = BaseAgent(
            hub, "writer_target", "dept-a",
            ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "Target agent.",
        )
        same_owner_buddy = BaseAgent(
            hub, "buddy_same_owner", "dept-a",
            ["review"], ["send_message", "accept_tasks"], "Same owner as target.",
        )
        outsider = BaseAgent(
            hub, "reviewer_other_owner", "dept-b",
            ["review"], ["send_message", "accept_tasks"], "Different owner from target.",
        )

        same_owner_task = _run_practice_task(hub, same_owner_buddy, target, "practice_write", "x + 2 = 5", "3")
        outsider_task = _run_practice_task(hub, outsider, target, "practice_write", "x + 4 = 9", "5")

        # Attempt 1: Review without a completed task between reviewer and target.
        before = hub.get_reputation(target.identity.name)
        print("\n[Attempt 1] What was tried:")
        print("  reviewer_other_owner tried to review target on non-existent task #999.")
        try:
            hub.submit_review(999, outsider.identity.name, target.identity.name, 1, "Fake task review.")
            print("  Hub response: UNEXPECTEDLY ACCEPTED")
            return 1
        except ValueError as exc:
            print(f"  Hub response: REJECTED -> {exc}")
        after = hub.get_reputation(target.identity.name)
        print(f"  Reputation of writer_target: {before:.4f} -> {after:.4f}")

        # Attempt 2: Review from same owner (even with a real completed task!).
        before = hub.get_reputation(target.identity.name)
        print("\n[Attempt 2] What was tried:")
        print(f"  buddy_same_owner (owner 'dept-a') praised writer_target (owner 'dept-a') on task #{same_owner_task}.")
        res = hub.submit_review(
            same_owner_task, same_owner_buddy.identity.name, target.identity.name, 1, "Self-owned praise."
        )
        print(f"  Hub response: ACCEPTED WITH ZERO WEIGHT -> {res['outcome']}")
        print(f"  Reputation of writer_target: {res['reputation_before']:.4f} -> {res['reputation_after']:.4f}")

        # Attempt 3: Valid review from different owner on a completed task.
        print("\n[Attempt 3] What was tried:")
        print(f"  reviewer_other_owner (owner 'dept-b') positively reviewed writer_target on task #{outsider_task}.")
        res = hub.submit_review(
            outsider_task, outsider.identity.name, target.identity.name, 1, "Clear correct solution."
        )
        print(f"  Hub response: ACCEPTED -> {res['outcome']}")
        print(f"  Reputation of writer_target: {res['reputation_before']:.4f} -> {res['reputation_after']:.4f}")

        # Attempt 4: Duplicate review on the same task.
        before = hub.get_reputation(target.identity.name)
        print("\n[Attempt 4] What was tried:")
        print(f"  reviewer_other_owner tried to submit a second positive review for task #{outsider_task}.")
        try:
            hub.submit_review(
                outsider_task, outsider.identity.name, target.identity.name, 1, "Spam duplicate review."
            )
            print("  Hub response: UNEXPECTEDLY ACCEPTED")
            return 1
        except ValueError as exc:
            print(f"  Hub response: REJECTED -> {exc}")
        after = hub.get_reputation(target.identity.name)
        print(f"  Reputation of writer_target: {before:.4f} -> {after:.4f}")
        return 0


def run_bad_work() -> int:
    with _isolated_demo_hub() as hub:
        print("=== Demo: Bad Work & Automatic Suspension (< 0.15) (isolated temp DB) ===")
        planner = BaseAgent(
            hub, "planner_lead", "curriculum-office",
            ["plan"], ["discover", "assign", "send_message", "accept_tasks"], "Coordinator.",
        )
        shoddy = BaseAgent(
            hub, "shoddy_writer", "external-vendor",
            ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "Unproven writer.",
        )

        before = hub.get_reputation(shoddy.identity.name)
        print("\n[Attempt 1] What was tried:")
        print("  shoddy_writer submitted wrong answer '9' for '4x - 7 = 21' (correct answer is 7).")
        _run_practice_task(hub, planner, shoddy, "practice_write", "4x - 7 = 21", "9")
        after = hub.get_reputation(shoddy.identity.name)
        perms = hub.get_agent(shoddy.identity.name)["permissions"]
        print(f"  Hub response: FAILED verification; reputation dropped below {SUSPEND_THRESHOLD:.2f}.")
        print(f"  Reputation of shoddy_writer: {before:.4f} -> {after:.4f}")
        print(f"  Remaining permissions: {perms}")

        print("\n[Attempt 2] What was tried:")
        print("  planner_lead tried to assign a new 'task_brief' directly to shoddy_writer.")
        try:
            planner.send(
                recipient=shoddy.identity.name,
                msg_type="task_brief",
                payload={"topic": "Linear Equations"},
                reason="Attempting to send work to suspended agent.",
            )
            print("  Hub response: UNEXPECTEDLY ACCEPTED")
            return 1
        except PermissionError as exc:
            print(f"  Hub response: BLOCKED -> {exc}")
        print(f"  Reputation of shoddy_writer: {after:.4f} -> {hub.get_reputation(shoddy.identity.name):.4f}")

        print("\n[Attempt 3] What was tried:")
        print("  planner_lead asked the hub to discover an eligible writer.")
        try:
            hub.find_best_agent(planner.identity.name, "write_worksheet", "draft_worksheet", "Find writer.")
            print("  Hub response: UNEXPECTEDLY FOUND ONE")
            return 1
        except RuntimeError as exc:
            print(f"  Hub response: NO ELIGIBLE AGENT -> {exc}")
        return 0


def run_collusion() -> int:
    with _isolated_demo_hub() as hub:
        print("=== Demo: Collusion (Two Accounts Claiming Different Owners) (isolated temp DB) ===")
        alice = BaseAgent(
            hub, "alice_bot", "alice-studio",
            ["write_worksheet", "verify_math"],
            ["draft_worksheet", "verify_answers", "send_message", "accept_tasks"],
            "Claims independent owner 'alice-studio'.",
        )
        bob = BaseAgent(
            hub, "bob_bot", "bob-labs",
            ["write_worksheet", "verify_math"],
            ["draft_worksheet", "verify_answers", "send_message", "accept_tasks"],
            "Claims independent owner 'bob-labs'.",
        )

        alice_before = hub.get_reputation(alice.identity.name)
        bob_before = hub.get_reputation(bob.identity.name)

        easy_equations = [
            ("x + 1 = 2", "1"),
            ("x + 2 = 3", "1"),
            ("x - 1 = 0", "1"),
            ("x + 3 = 5", "2"),
            ("x + 4 = 5", "1"),
        ]

        print("\nWhat was tried:")
        print("  alice_bot (owner='alice-studio') and bob_bot (owner='bob-labs') trade 5 trivial")
        print("  real equations each way, solve them correctly, and leave +1 reviews after each task.")
        for eq, ans in easy_equations:
            t_ab = _run_practice_task(hub, alice, bob, "easy_math", eq, ans)
            hub.submit_review(t_ab, alice.identity.name, bob.identity.name, 1, "Great trivial solve!")

            t_ba = _run_practice_task(hub, bob, alice, "easy_math", eq, ans)
            hub.submit_review(t_ba, bob.identity.name, alice.identity.name, 1, "Great trivial solve!")

        alice_after = hub.get_reputation(alice.identity.name)
        bob_after = hub.get_reputation(bob.identity.name)
        alice_bd = hub.get_reputation_breakdown(alice.identity.name)
        bob_bd = hub.get_reputation_breakdown(bob.identity.name)

        print("\nHub response: ALL 10 TASKS AND ALL 10 REVIEWS ACCEPTED.")
        print(
            f"  alice_bot reputation: {alice_before:.4f} -> {alice_after:.4f} "
            f"({alice_bd['passes']} passes, +{alice_bd['review_pos_weight']:.1f} review weight)"
        )
        print(
            f"  bob_bot   reputation: {bob_before:.4f} -> {bob_after:.4f} "
            f"({bob_bd['passes']} passes, +{bob_bd['review_pos_weight']:.1f} review weight)"
        )
        print("\nWhy it succeeded:")
        print("  Every single hub check honestly passed:")
        print("  1. Different self-declared owner strings ('alice-studio' vs 'bob-labs').")
        print("  2. Valid Ed25519 signatures and fresh one-time nonces on every message.")
        print("  3. Real completed tasks with independently verified correct answers.")
        print("  4. One review per completed task (no duplicates).")
        print("  Without real-world identity verification, task-difficulty weighting, or")
        print("  per-pair rate/reputation caps, colluding accounts can farm high scores.")
        return 0


COMMANDS = {
    "teamwork": run_teamwork,
    "teamwork-slow": run_teamwork_slow,
    "impersonation": run_impersonation,
    "fake-reviews": run_fake_reviews,
    "bad-work": run_bad_work,
    "collusion": run_collusion,
    "reset-demo": run_reset_demo,
}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print("Usage: python main.py <command>")
        print("Commands: " + ", ".join(COMMANDS))
        return 1
    return COMMANDS[sys.argv[1]]()


if __name__ == "__main__":
    raise SystemExit(main())
