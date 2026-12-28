"""Tests for cross-process stop flags, hub enforcement, and mid-run stopping."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from agents import BaseAgent
from hub import AgentStoppedError, Hub


class TestStopFlags(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_hub.db"
        self.worksheet_path = Path(self.tmpdir.name) / "worksheet.md"
        self.hub = Hub(str(self.db_path))

    def tearDown(self) -> None:
        self.hub.close()
        self.tmpdir.cleanup()

    def test_stop_blocks_message_assignment_and_result_acceptance(self) -> None:
        planner = BaseAgent(
            self.hub, "planner", "ops",
            ["plan"], ["discover", "assign", "send_message", "accept_tasks"], "test",
        )
        writer = BaseAgent(
            self.hub, "writer", "math",
            ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test",
        )

        # Stop flag written by a separate Hub connection simulates another process.
        other_conn = Hub(str(self.db_path))
        try:
            other_conn.stop_agent("writer", reason="Unit test stop.")
        finally:
            other_conn.close()

        # 1. Task assignment (find_best_agent) skips stopped writer.
        with self.assertRaises(RuntimeError):
            self.hub.find_best_agent("planner", "write_worksheet", "draft_worksheet", "find writer")

        # 2. Message delivery is blocked (recipient stopped).
        with self.assertRaises(AgentStoppedError):
            planner.send("writer", "task_brief", {"topic": "Linear Equations"}, "should block")

        # 3. Result acceptance is blocked and does not change reputation.
        rep_before = self.hub.get_reputation("writer")
        with self.assertRaises(AgentStoppedError):
            self.hub.record_task_result("planner", "writer", "practice_write", True, "ok", "should block")
        self.assertEqual(self.hub.get_reputation("writer"), rep_before)

        # 4. Resume restores all three operations.
        self.hub.resume_agent("writer", reason="Unit test resume.")
        chosen = self.hub.find_best_agent("planner", "write_worksheet", "draft_worksheet", "find writer")
        self.assertEqual(chosen["name"], "writer")
        planner.send("writer", "task_brief", {"topic": "Linear Equations"}, "allowed now")
        self.hub.record_task_result("planner", "writer", "practice_write", True, "ok", "allowed now")
        self.assertGreater(self.hub.get_reputation("writer"), rep_before)

    def test_stop_all_and_resume_all(self) -> None:
        a = BaseAgent(self.hub, "a", "o1", ["plan"], ["send_message", "accept_tasks"], "test")
        BaseAgent(self.hub, "b", "o2", ["write_worksheet"], ["draft_worksheet", "send_message", "accept_tasks"], "test")
        self.hub.stop_all("emergency stop")
        self.assertTrue(self.hub.is_stopped("a"))
        self.assertTrue(self.hub.is_stopped("b"))
        with self.assertRaises(AgentStoppedError):
            a.send("b", "ping", {}, "blocked by stop all")
        with self.assertRaises(AgentStoppedError):
            self.hub.find_best_agent("a", "write_worksheet", "draft_worksheet", "blocked")

        self.hub.resume_all("operator resumed all")
        self.assertFalse(self.hub.is_stopped("a"))
        self.assertFalse(self.hub.is_stopped("b"))
        a.send("b", "ping", {}, "allowed after resume all")

    def test_start_while_stopped_returns_clear_message(self) -> None:
        env = os.environ.copy()
        env["HUB_DB_PATH"] = str(self.db_path)
        env["WORKSHEET_PATH"] = str(self.worksheet_path)
        main_py = Path(__file__).with_name("main.py")

        BaseAgent(self.hub, "planner_lead", "curriculum-office", ["plan"], ["send_message", "accept_tasks"], "test")
        self.hub.stop_agent("planner_lead", "stopped before start")

        proc = subprocess.run(
            [sys.executable, str(main_py), "teamwork-slow"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("CANNOT START", proc.stdout)
        self.assertIn("planner_lead", proc.stdout)
        self.assertIn("Resume", proc.stdout)

    def test_slow_teamwork_stops_midway_across_processes(self) -> None:
        env = os.environ.copy()
        env["HUB_DB_PATH"] = str(self.db_path)
        env["WORKSHEET_PATH"] = str(self.worksheet_path)

        main_py = Path(__file__).with_name("main.py")
        proc = subprocess.Popen(
            [sys.executable, str(main_py), "teamwork-slow"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )

        # Wait until the subprocess registers agents and logs start_teamwork.
        deadline = time.time() + 10.0
        started = False
        while time.time() < deadline:
            reader = Hub(str(self.db_path))
            try:
                logs = reader.get_action_logs()
                if any(e["action"] == "start_teamwork" for e in logs) and len(reader.list_agents()) >= 3:
                    started = True
                    break
            finally:
                reader.close()
            time.sleep(0.1)

        self.assertTrue(started, "Slow teamwork subprocess did not start in time.")

        controller = Hub(str(self.db_path))
        try:
            controller.stop_all("Mid-run stop from test process.")
        finally:
            controller.close()

        exit_code = proc.wait(timeout=10.0)
        output = ""
        if proc.stdout:
            output = proc.stdout.read()
            proc.stdout.close()

        self.assertEqual(exit_code, 2, f"Expected stop exit code 2, got {exit_code}. Output:\n{output}")
        self.assertIn("STOPPED MIDWAY", output)
        self.assertFalse(self.worksheet_path.exists(), "Worksheet should not be saved when stopped midway.")

        check = Hub(str(self.db_path))
        try:
            actions = [e["action"] for e in check.get_action_logs()]
            self.assertIn("stop_all", actions)
            self.assertIn("blocked_by_stop_flag", actions)
            self.assertIn("teamwork_stopped_midway", actions)
        finally:
            check.close()

    def test_stop_writer_after_slow_task_starts_rejects_its_result(self) -> None:
        env = os.environ.copy()
        env["HUB_DB_PATH"] = str(self.db_path)
        env["WORKSHEET_PATH"] = str(self.worksheet_path)

        main_py = Path(__file__).with_name("main.py")
        proc = subprocess.Popen(
            [sys.executable, str(main_py), "teamwork-slow"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )

        # Wait until Planner has chosen writer_pro (so practice seeding finished and main task started).
        deadline = time.time() + 12.0
        writer_chosen = False
        rep_before_stop = 0.0
        while time.time() < deadline:
            reader = Hub(str(self.db_path))
            try:
                logs = reader.get_action_logs()
                if any(
                    e["action"] == "choose_partner" and e["details"].get("chosen") == "writer_pro"
                    for e in logs
                ):
                    rep_before_stop = reader.get_reputation("writer_pro")
                    writer_chosen = True
                    break
            finally:
                reader.close()
            time.sleep(0.1)

        self.assertTrue(writer_chosen, "Slow teamwork never reached writer_pro selection in time.")

        # Stop ONLY writer_pro from the parent process while teamwork-slow is active.
        controller = Hub(str(self.db_path))
        try:
            controller.stop_agent("writer_pro", "Stopped writer mid-task in test.")
        finally:
            controller.close()

        exit_code = proc.wait(timeout=15.0)
        output = ""
        if proc.stdout:
            output = proc.stdout.read()
            proc.stdout.close()

        self.assertEqual(exit_code, 2, f"Expected exit code 2, got {exit_code}. Output:\n{output}")
        self.assertIn("writer_pro", output)
        self.assertFalse(self.worksheet_path.exists(), "No worksheet should be saved after writer stop.")

        verify = Hub(str(self.db_path))
        try:
            worksheet_rows = verify.conn.execute(
                "SELECT COUNT(*) FROM tasks WHERE worker = 'writer_pro' AND task_type = 'worksheet'"
            ).fetchone()[0]
            self.assertEqual(worksheet_rows, 0, "No worksheet result should be accepted from stopped writer.")
            self.assertEqual(verify.get_reputation("writer_pro"), rep_before_stop)
            actions = [e["action"] for e in verify.get_action_logs()]
            self.assertIn("blocked_by_stop_flag", actions)
            self.assertIn("teamwork_stopped_midway", actions)
        finally:
            verify.close()


if __name__ == "__main__":
    unittest.main()
