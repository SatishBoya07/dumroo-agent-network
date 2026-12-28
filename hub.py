"""SQLite-backed Hub: dynamic reputation, signed messages, nonces, tasks, reviews, and logs."""

from datetime import datetime, timezone
import json
import secrets
import sqlite3
from typing import Any

from ed25519_util import sign_message, verify_message

REVIEW_WEIGHT = 0.2
SUSPEND_THRESHOLD = 0.15
TASK_MESSAGE_TYPES = {"task_brief", "check_request", "practice_task"}


class AgentStoppedError(PermissionError):
    """Raised when a hub operation is blocked because an agent is stopped."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_message_bytes(envelope: dict[str, Any]) -> bytes:
    """Serialize the signable message fields deterministically."""
    body = {
        "sender": envelope["sender"],
        "recipient": envelope["recipient"],
        "msg_type": envelope["msg_type"],
        "payload": envelope["payload"],
        "nonce": envelope["nonce"],
        "timestamp": envelope["timestamp"],
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


class Hub:
    def __init__(self, db_path: str = "hub.db") -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, timeout=5.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA busy_timeout=5000;")
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agents (
                name TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                skills TEXT NOT NULL,
                permissions TEXT NOT NULL,
                public_key TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                requester TEXT NOT NULL,
                worker TEXT NOT NULL,
                task_type TEXT NOT NULL,
                passed INTEGER NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                reviewer TEXT NOT NULL,
                target TEXT NOT NULL,
                rating INTEGER NOT NULL,
                weight REAL NOT NULL,
                counted INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(task_id, reviewer)
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender TEXT NOT NULL,
                recipient TEXT NOT NULL,
                msg_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                nonce TEXT UNIQUE NOT NULL,
                timestamp TEXT NOT NULL,
                signature TEXT NOT NULL,
                verified INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS used_nonces (
                nonce TEXT PRIMARY KEY,
                sender TEXT NOT NULL,
                used_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS action_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT NOT NULL,
                details TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stop_flags (
                agent_name TEXT PRIMARY KEY,
                stopped INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def log_action(
        self,
        actor: str,
        action: str,
        reason: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO action_logs (timestamp, actor, action, reason, details)
            VALUES (?, ?, ?, ?, ?)
            """,
            (_now_iso(), actor, action, reason, json.dumps(details or {}, sort_keys=True)),
        )
        self.conn.commit()

    def register_agent(
        self,
        name: str,
        owner: str,
        skills: list[str],
        permissions: list[str],
        public_key: str,
        reason: str,
        replace: bool = False,
    ) -> None:
        existing = self.conn.execute(
            "SELECT name FROM agents WHERE name = ?", (name,)
        ).fetchone()
        if existing:
            if not replace:
                raise sqlite3.IntegrityError(f"Agent '{name}' already exists.")
            # Preserve owner, skills, permissions (including penalties!), and stop flags.
            self.conn.execute(
                "UPDATE agents SET public_key = ? WHERE name = ?",
                (public_key, name),
            )
            self.conn.commit()
            self._sync_accept_tasks_permission(name)
            rep = self.get_reputation(name)
            self.log_action(
                actor="hub",
                action="refresh_agent_key",
                reason=f"Refreshed Ed25519 key for '{name}' while preserving permissions, stop flag, and history.",
                details={
                    "agent": name,
                    "reputation": round(rep, 4),
                    "public_key_preview": public_key[:16] + "...",
                },
            )
            return

        self.conn.execute(
            """
            INSERT INTO agents (name, owner, skills, permissions, public_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                owner,
                json.dumps(skills),
                json.dumps(permissions),
                public_key,
                _now_iso(),
            ),
        )
        self.conn.execute(
            """
            INSERT OR IGNORE INTO stop_flags (agent_name, stopped, reason, updated_at)
            VALUES (?, 0, '', ?)
            """,
            (name, _now_iso()),
        )
        self.conn.commit()
        rep = self.get_reputation(name)
        self.log_action(
            actor="hub",
            action="register_agent",
            reason=reason,
            details={
                "agent": name,
                "owner": owner,
                "skills": skills,
                "permissions": permissions,
                "initial_reputation": round(rep, 4),
                "public_key_preview": public_key[:16] + "...",
            },
        )

    def stop_agent(self, agent_name: str, reason: str = "Stopped from dashboard.") -> None:
        self.conn.execute(
            """
            INSERT INTO stop_flags (agent_name, stopped, reason, updated_at)
            VALUES (?, 1, ?, ?)
            ON CONFLICT(agent_name) DO UPDATE SET
                stopped = 1,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (agent_name, reason, _now_iso()),
        )
        self.conn.commit()
        self.log_action(
            actor="operator",
            action="stop_agent",
            reason=f"Stopped '{agent_name}': {reason}",
            details={"agent": agent_name},
        )

    def resume_agent(self, agent_name: str, reason: str = "Resumed from dashboard.") -> None:
        self.conn.execute(
            """
            INSERT INTO stop_flags (agent_name, stopped, reason, updated_at)
            VALUES (?, 0, ?, ?)
            ON CONFLICT(agent_name) DO UPDATE SET
                stopped = 0,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (agent_name, reason, _now_iso()),
        )
        self.conn.commit()
        self.log_action(
            actor="operator",
            action="resume_agent",
            reason=f"Resumed '{agent_name}': {reason}",
            details={"agent": agent_name},
        )

    def stop_all(self, reason: str = "Emergency Stop All triggered.") -> list[str]:
        rows = self.conn.execute("SELECT name FROM agents ORDER BY name ASC").fetchall()
        names = [row["name"] for row in rows]
        now = _now_iso()
        for name in names:
            self.conn.execute(
                """
                INSERT INTO stop_flags (agent_name, stopped, reason, updated_at)
                VALUES (?, 1, ?, ?)
                ON CONFLICT(agent_name) DO UPDATE SET
                    stopped = 1,
                    reason = excluded.reason,
                    updated_at = excluded.updated_at
                """,
                (name, reason, now),
            )
        self.conn.commit()
        self.log_action(
            actor="operator",
            action="stop_all",
            reason=f"Stopped all {len(names)} agent(s): {reason}",
            details={"agents": names},
        )
        return names

    def resume_all(self, reason: str = "Resume All triggered.") -> list[str]:
        rows = self.conn.execute("SELECT name FROM agents ORDER BY name ASC").fetchall()
        names = [row["name"] for row in rows]
        now = _now_iso()
        for name in names:
            self.conn.execute(
                """
                INSERT INTO stop_flags (agent_name, stopped, reason, updated_at)
                VALUES (?, 0, ?, ?)
                ON CONFLICT(agent_name) DO UPDATE SET
                    stopped = 0,
                    reason = excluded.reason,
                    updated_at = excluded.updated_at
                """,
                (name, reason, now),
            )
        self.conn.commit()
        self.log_action(
            actor="operator",
            action="resume_all",
            reason=f"Resumed all {len(names)} agent(s): {reason}",
            details={"agents": names},
        )
        return names

    def is_stopped(self, agent_name: str) -> bool:
        row = self.conn.execute(
            "SELECT stopped FROM stop_flags WHERE agent_name = ?",
            (agent_name,),
        ).fetchone()
        return bool(row and row["stopped"])

    def get_stop_info(self, agent_name: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT stopped, reason, updated_at FROM stop_flags WHERE agent_name = ?",
            (agent_name,),
        ).fetchone()
        if not row:
            return {"stopped": False, "reason": "", "updated_at": ""}
        return {
            "stopped": bool(row["stopped"]),
            "reason": row["reason"],
            "updated_at": row["updated_at"],
        }

    def assert_not_stopped(self, agent_name: str, context: str) -> None:
        info = self.get_stop_info(agent_name)
        if info["stopped"]:
            why = info["reason"] or "stop flag is set in hub.db"
            msg = f"Blocked {context}: agent '{agent_name}' is STOPPED ({why})."
            self.log_action(
                actor="hub",
                action="blocked_by_stop_flag",
                reason=msg,
                details={"agent": agent_name, "context": context},
            )
            raise AgentStoppedError(msg)

    def list_agents(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT name FROM agents ORDER BY name ASC").fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            agent = self.get_agent(row["name"])
            if agent:
                result.append(agent)
        return result

    def get_reputation_breakdown(self, agent_name: str) -> dict[str, Any]:
        """Compute reputation strictly from stored task and review history.

        Formula: (passes + 1) / (passes + 3 * fails + 5)
        Valid reviews add a small REVIEW_WEIGHT (0.2) to passes or fails.
        Same-owner reviews are stored with weight 0.0 and counted = 0.
        """
        passes = self.conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE worker = ? AND passed = 1",
            (agent_name,),
        ).fetchone()[0]
        fails = self.conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE worker = ? AND passed = 0",
            (agent_name,),
        ).fetchone()[0]
        review_pos = self.conn.execute(
            "SELECT COALESCE(SUM(weight), 0.0) FROM reviews WHERE target = ? AND rating > 0 AND counted = 1",
            (agent_name,),
        ).fetchone()[0]
        review_neg = self.conn.execute(
            "SELECT COALESCE(SUM(weight), 0.0) FROM reviews WHERE target = ? AND rating < 0 AND counted = 1",
            (agent_name,),
        ).fetchone()[0]

        eff_passes = passes + review_pos
        eff_fails = fails + review_neg
        score = (eff_passes + 1.0) / (eff_passes + 3.0 * eff_fails + 5.0)
        return {
            "passes": passes,
            "fails": fails,
            "review_pos_weight": round(review_pos, 4),
            "review_neg_weight": round(review_neg, 4),
            "score": score,
        }

    def get_reputation(self, agent_name: str) -> float:
        return self.get_reputation_breakdown(agent_name)["score"]

    def _sync_accept_tasks_permission(self, agent_name: str) -> None:
        agent = self.get_agent(agent_name)
        if not agent:
            return
        rep = agent["reputation"]
        perms = list(agent["permissions"])
        if rep < SUSPEND_THRESHOLD and "accept_tasks" in perms:
            perms.remove("accept_tasks")
            self.conn.execute(
                "UPDATE agents SET permissions = ? WHERE name = ?",
                (json.dumps(perms), agent_name),
            )
            self.conn.commit()
            self.log_action(
                actor="hub",
                action="revoke_permission",
                reason=(
                    f"Removed 'accept_tasks' from '{agent_name}' because reputation "
                    f"{rep:.4f} fell below threshold {SUSPEND_THRESHOLD:.2f}."
                ),
                details={"agent": agent_name, "reputation": round(rep, 4)},
            )

    def get_agent(self, name: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM agents WHERE name = ?", (name,)).fetchone()
        if not row:
            return None
        return {
            "name": row["name"],
            "owner": row["owner"],
            "skills": json.loads(row["skills"]),
            "permissions": json.loads(row["permissions"]),
            "reputation": self.get_reputation(row["name"]),
            "reputation_breakdown": self.get_reputation_breakdown(row["name"]),
            "stopped": self.is_stopped(row["name"]),
            "public_key": row["public_key"],
            "created_at": row["created_at"],
        }

    def record_task_result(
        self,
        requester: str,
        worker: str,
        task_type: str,
        passed: bool,
        summary: str,
        reason: str,
    ) -> int:
        if not self.get_agent(requester) or not self.get_agent(worker):
            raise ValueError("Requester and worker must both be registered agents.")

        # Check stop flags before accepting any task result.
        self.assert_not_stopped(requester, f"result acceptance for task '{task_type}'")
        self.assert_not_stopped(worker, f"result acceptance for task '{task_type}'")

        before = self.get_reputation(worker)
        cur = self.conn.execute(
            """
            INSERT INTO tasks (requester, worker, task_type, passed, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (requester, worker, task_type, 1 if passed else 0, summary, _now_iso()),
        )
        self.conn.commit()
        task_id = int(cur.lastrowid)
        after = self.get_reputation(worker)

        self.log_action(
            actor="hub",
            action="record_task_result",
            reason=reason,
            details={
                "task_id": task_id,
                "requester": requester,
                "worker": worker,
                "task_type": task_type,
                "passed": passed,
                "reputation_before": round(before, 4),
                "reputation_after": round(after, 4),
            },
        )
        self._sync_accept_tasks_permission(worker)
        return task_id

    def submit_review(
        self,
        task_id: int,
        reviewer_name: str,
        target_name: str,
        rating: int,
        reason: str,
    ) -> dict[str, Any]:
        """Record a peer review with strict rules:
        - requires a completed task between reviewer and target
        - counts at most once per (task_id, reviewer)
        - small weight (REVIEW_WEIGHT = 0.2)
        - zero weight when reviewer and target share the same owner
        """
        if rating not in (1, -1):
            raise ValueError("Rating must be +1 (positive) or -1 (negative).")

        reviewer = self.get_agent(reviewer_name)
        target = self.get_agent(target_name)
        if not reviewer or not target:
            raise ValueError("Reviewer and target must both be registered agents.")

        task = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not task:
            self.log_action(
                actor=reviewer_name,
                action="reject_review",
                reason=f"Rejected review: task #{task_id} does not exist.",
                details={"target": target_name},
            )
            raise ValueError(f"Task #{task_id} not found.")

        participants = {task["requester"], task["worker"]}
        if {reviewer_name, target_name} != participants:
            self.log_action(
                actor=reviewer_name,
                action="reject_review",
                reason=(
                    f"Rejected review: no completed task #{task_id} exists between "
                    f"'{reviewer_name}' and '{target_name}'."
                ),
                details={"task_id": task_id, "target": target_name},
            )
            raise ValueError(
                f"No completed task #{task_id} between {reviewer_name} and {target_name}."
            )

        dup = self.conn.execute(
            "SELECT id FROM reviews WHERE task_id = ? AND reviewer = ?",
            (task_id, reviewer_name),
        ).fetchone()
        if dup:
            self.log_action(
                actor=reviewer_name,
                action="reject_duplicate_review",
                reason=(
                    f"Rejected duplicate review: '{reviewer_name}' already reviewed "
                    f"task #{task_id}; each review counts once."
                ),
                details={"task_id": task_id, "target": target_name},
            )
            raise ValueError(f"Duplicate review: task #{task_id} already reviewed by {reviewer_name}.")

        before = self.get_reputation(target_name)
        same_owner = reviewer["owner"] == target["owner"]
        weight = 0.0 if same_owner else REVIEW_WEIGHT
        counted = 0 if same_owner else 1

        self.conn.execute(
            """
            INSERT INTO reviews (task_id, reviewer, target, rating, weight, counted, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, reviewer_name, target_name, rating, weight, counted, reason, _now_iso()),
        )
        self.conn.commit()
        after = self.get_reputation(target_name)

        if same_owner:
            outcome = f"same owner '{reviewer['owner']}': stored with weight 0.0 (ignored)"
            action = "review_zero_weight_same_owner"
        else:
            outcome = f"accepted with small weight {weight:.1f}"
            action = "accept_review"

        self.log_action(
            actor=reviewer_name,
            action=action,
            reason=f"{reason} ({outcome}).",
            details={
                "task_id": task_id,
                "target": target_name,
                "rating": rating,
                "weight": weight,
                "reputation_before": round(before, 4),
                "reputation_after": round(after, 4),
            },
        )
        self._sync_accept_tasks_permission(target_name)
        return {
            "task_id": task_id,
            "reviewer": reviewer_name,
            "target": target_name,
            "same_owner": same_owner,
            "weight": weight,
            "reputation_before": before,
            "reputation_after": after,
            "outcome": outcome,
        }

    def find_best_agent(
        self,
        requester: str,
        required_skill: str,
        required_permission: str,
        reason: str,
    ) -> dict[str, Any]:
        # Requester itself cannot assign tasks while stopped.
        self.assert_not_stopped(
            requester,
            f"task assignment (skill='{required_skill}', permission='{required_permission}')",
        )
        rows = self.conn.execute("SELECT * FROM agents").fetchall()
        eligible: list[dict[str, Any]] = []
        rejected: list[dict[str, str]] = []

        for row in rows:
            if row["name"] == requester:
                continue
            skills = json.loads(row["skills"])
            permissions = json.loads(row["permissions"])
            reputation = self.get_reputation(row["name"])

            if self.is_stopped(row["name"]):
                rejected.append({"agent": row["name"], "why": "stopped by operator"})
                continue
            if required_skill not in skills:
                rejected.append({"agent": row["name"], "why": f"missing skill '{required_skill}'"})
                continue
            if required_permission not in permissions:
                rejected.append(
                    {"agent": row["name"], "why": f"missing permission '{required_permission}'"}
                )
                continue
            if "accept_tasks" not in permissions or reputation < SUSPEND_THRESHOLD:
                rejected.append(
                    {
                        "agent": row["name"],
                        "why": f"suspended (reputation {reputation:.4f} < {SUSPEND_THRESHOLD:.2f})",
                    }
                )
                continue

            eligible.append(
                {
                    "name": row["name"],
                    "owner": row["owner"],
                    "skills": skills,
                    "permissions": permissions,
                    "reputation": reputation,
                    "public_key": row["public_key"],
                }
            )

        eligible.sort(key=lambda a: (a["reputation"], a["name"]), reverse=True)

        if not eligible:
            self.log_action(
                actor=requester,
                action="discover_partner_failed",
                reason=(
                    f"No eligible agent for skill='{required_skill}' and "
                    f"permission='{required_permission}'."
                ),
                details={"rejected": rejected},
            )
            raise RuntimeError(
                f"No eligible agent for skill={required_skill}, permission={required_permission}"
            )

        chosen = eligible[0]
        breakdown = self.get_reputation_breakdown(chosen["name"])
        choice_reason = (
            f"{reason} Selected '{chosen['name']}' (reputation {chosen['reputation']:.4f} from "
            f"{breakdown['passes']} pass/{breakdown['fails']} fail, owner '{chosen['owner']}') "
            f"because it has skill '{required_skill}', permission '{required_permission}', "
            f"'accept_tasks', and the highest history-based reputation among "
            f"{len(eligible)} eligible candidate(s)."
        )
        self.log_action(
            actor=requester,
            action="choose_partner",
            reason=choice_reason,
            details={
                "required_skill": required_skill,
                "required_permission": required_permission,
                "chosen": chosen["name"],
                "eligible_candidates": [
                    {"agent": c["name"], "reputation": round(c["reputation"], 4)} for c in eligible
                ],
                "rejected_candidates": rejected,
            },
        )
        return chosen

    def build_signed_message(
        self,
        sender: str,
        recipient: str,
        msg_type: str,
        payload: dict[str, Any],
        private_key_hex: str,
        nonce: str | None = None,
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "sender": sender,
            "recipient": recipient,
            "msg_type": msg_type,
            "payload": payload,
            "nonce": nonce or secrets.token_hex(16),
            "timestamp": _now_iso(),
        }
        envelope["signature"] = sign_message(private_key_hex, canonical_message_bytes(envelope))
        return envelope

    def deliver_message(self, envelope: dict[str, Any], reason: str) -> int:
        sender_name = envelope.get("sender", "")
        recipient_name = envelope.get("recipient", "")
        msg_type = envelope.get("msg_type", "")
        nonce = envelope.get("nonce", "")
        signature = envelope.get("signature", "")

        sender = self.get_agent(sender_name)
        recipient = self.get_agent(recipient_name)
        if not sender:
            self.log_action("hub", "reject_message", f"Unknown sender '{sender_name}'.")
            raise ValueError(f"Unknown sender: {sender_name}")
        if not recipient:
            self.log_action("hub", "reject_message", f"Unknown recipient '{recipient_name}'.")
            raise ValueError(f"Unknown recipient: {recipient_name}")

        # Always check stop flags before delivering any message or task assignment.
        self.assert_not_stopped(sender_name, f"message '{msg_type}' to '{recipient_name}'")
        self.assert_not_stopped(recipient_name, f"message '{msg_type}' from '{sender_name}'")

        if "send_message" not in sender["permissions"]:
            self.log_action(
                "hub",
                "reject_message",
                f"Sender '{sender_name}' lacks 'send_message' permission.",
            )
            raise PermissionError(f"Sender lacks send_message permission: {sender_name}")
        if msg_type in TASK_MESSAGE_TYPES:
            if "accept_tasks" not in recipient["permissions"] or recipient["reputation"] < SUSPEND_THRESHOLD:
                self.log_action(
                    "hub",
                    "reject_suspended_recipient",
                    (
                        f"Blocked '{msg_type}' to '{recipient_name}': lacks 'accept_tasks' "
                        f"(reputation {recipient['reputation']:.4f} < {SUSPEND_THRESHOLD:.2f})."
                    ),
                )
                raise PermissionError(
                    f"Recipient '{recipient_name}' is suspended and cannot accept tasks "
                    f"(reputation {recipient['reputation']:.4f})."
                )
        if not nonce:
            self.log_action("hub", "reject_message", "Message missing one-time nonce.")
            raise ValueError("Missing nonce")

        used = self.conn.execute(
            "SELECT nonce FROM used_nonces WHERE nonce = ?", (nonce,)
        ).fetchone()
        if used:
            self.log_action(
                "hub",
                "reject_replay",
                f"Nonce '{nonce[:12]}...' was already used; rejected replay attack.",
                details={"sender": sender_name, "recipient": recipient_name},
            )
            raise ValueError(f"Replay detected: nonce already used ({nonce})")

        if not verify_message(sender["public_key"], canonical_message_bytes(envelope), signature):
            self.log_action(
                "hub",
                "reject_invalid_signature",
                f"Ed25519 signature verification failed for sender '{sender_name}'.",
                details={"recipient": recipient_name, "nonce_preview": nonce[:12] + "..."},
            )
            raise ValueError(f"Invalid Ed25519 signature from {sender_name}")

        self.conn.execute(
            "INSERT INTO used_nonces (nonce, sender, used_at) VALUES (?, ?, ?)",
            (nonce, sender_name, _now_iso()),
        )
        cur = self.conn.execute(
            """
            INSERT INTO messages
                (sender, recipient, msg_type, payload, nonce, timestamp, signature, verified)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                sender_name,
                recipient_name,
                msg_type,
                json.dumps(envelope["payload"], sort_keys=True),
                nonce,
                envelope["timestamp"],
                signature,
            ),
        )
        self.conn.commit()
        msg_id = int(cur.lastrowid)

        self.log_action(
            actor=sender_name,
            action="send_signed_message",
            reason=reason,
            details={
                "message_id": msg_id,
                "recipient": recipient_name,
                "msg_type": msg_type,
                "nonce_preview": nonce[:12] + "...",
                "signature_verified": True,
            },
        )
        return msg_id

    def verify_all_messages(self) -> tuple[int, int]:
        rows = self.conn.execute("SELECT * FROM messages ORDER BY id ASC").fetchall()
        valid = 0
        for row in rows:
            sender = self.get_agent(row["sender"])
            if not sender:
                continue
            envelope = {
                "sender": row["sender"],
                "recipient": row["recipient"],
                "msg_type": row["msg_type"],
                "payload": json.loads(row["payload"]),
                "nonce": row["nonce"],
                "timestamp": row["timestamp"],
            }
            if verify_message(sender["public_key"], canonical_message_bytes(envelope), row["signature"]):
                valid += 1
        return valid, len(rows)

    def get_action_logs(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM action_logs ORDER BY id ASC").fetchall()
        return [
            {
                "id": row["id"],
                "timestamp": row["timestamp"],
                "actor": row["actor"],
                "action": row["action"],
                "reason": row["reason"],
                "details": json.loads(row["details"]),
            }
            for row in rows
        ]
