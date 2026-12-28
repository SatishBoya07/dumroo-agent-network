# Dumroo AI — Multi-Agent Hub Submission

## 1. Design
A zero-API-key, local Python system backed by SQLite (`hub.db`, WAL mode) with six core files:
- `ed25519_util.py`: pure-Python RFC 8032 Ed25519 signing/verification (no external crypto package).
- `hub.py`: stores `agents` (owner, skills, permissions, public key only), `tasks`, `reviews`, `messages`, `used_nonces`, `stop_flags`, and `action_logs`. Every message is signed with a one-time nonce; every action logs actor, action, and reason.
- `agents.py`: `PlannerAgent`, `WriterAgent`, and `CheckerAgent`. The Planner discovers partners by skill, permission, active stop status, and highest history-based reputation. The Checker parses each linear equation safely with `Fraction` arithmetic (no `eval()`) and checks `LHS == RHS` independently.
- `main.py`: CLI commands (`teamwork`, `teamwork-slow`, `impersonation`, `fake-reviews`, `bad-work`, `collusion`, `reset-demo`). History persists across runs; attack demos use isolated temp DBs.
- `dashboard.py`: live Streamlit dashboard with agent profiles, action timeline, Stop/Resume per agent, Stop All, Resume All, and a non-blocking subprocess launcher for `teamwork-slow` (2s/step). Cross-process stop flags are enforced before every message, task assignment, and result acceptance.
- `test_security_and_history.py` and `test_stop_flags.py`: 10 automated pytest/unittest checks.

## 2. Reputation: Why It Is Hard to Cheat — and Where It Isn't
Computed live from stored history (never hardcoded):
`reputation = (effective_passes + 1) / (effective_passes + 3 * effective_fails + 5)`
- **Hard to cheat:** New agents start low (`0.2000`). Failures carry 3× penalty weight. Only hub-verified completed tasks count at weight `1.0`. Reviews require a completed task between the two agents, count once per `(task_id, reviewer)`, carry small weight (`0.2`), and count `0.0` when reviewer and target share the same `owner`. Running `teamwork` never erases history or restores revoked permissions.
- **Where it isn't:** Owners are self-declared strings, and task difficulty is not weighted. Anyone controlling two accounts with different owner names can farm easy verified tasks and reciprocal reviews.

## 3. Attack Results (Fresh Isolated Runs)

| Command | What Was Tried | Hub Response | Reputation Before → After |
|---|---|---|---|
| `impersonation` (wrong key) | Impostor signed a message claiming `sender='writer_pro'` with a different Ed25519 key | `REJECTED -> Invalid Ed25519 signature from writer_pro` | `writer_pro`: `0.2000 → 0.2000` |
| `impersonation` (replay) | Replayed `planner_lead`'s delivered message with nonce `c2be9217a2f7...` | `REJECTED -> Replay detected: nonce already used` | `planner_lead`: `0.2000 → 0.2000` |
| `fake-reviews` (no task) | `reviewer_other_owner` reviewed `writer_target` on non-existent task `#999` | `REJECTED -> Task #999 not found.` | `writer_target`: `0.4286 → 0.4286` |
| `fake-reviews` (same owner) | `buddy_same_owner` (`dept-a`) praised `writer_target` (`dept-a`) on task `#1` | `ACCEPTED WITH ZERO WEIGHT` (`0.0`, ignored) | `writer_target`: `0.4286 → 0.4286` |
| `fake-reviews` (valid) | `reviewer_other_owner` (`dept-b`) praised `writer_target` on task `#2` | `ACCEPTED` (small weight `0.2`) | `writer_target`: `0.4286 → 0.4444` |
| `fake-reviews` (duplicate) | Second positive review by `reviewer_other_owner` for task `#2` | `REJECTED -> Duplicate review` | `writer_target`: `0.4444 → 0.4444` |
| `bad-work` | `shoddy_writer` answered `'9'` for `4x - 7 = 21` (correct: `7`), then Planner tried assigning/discovering it | Failed check; `accept_tasks` revoked (left `['draft_worksheet', 'send_message']`); direct `task_brief` `BLOCKED`; discovery returned `NO ELIGIBLE AGENT` | `shoddy_writer`: `0.2000 → 0.1250` |
| `collusion` | `alice_bot` (`alice-studio`) and `bob_bot` (`bob-labs`) traded 5 trivial real equations each way + `+1` reviews | `ALL 10 TASKS AND ALL 10 REVIEWS ACCEPTED` | `alice_bot`: `0.2000 → 0.6364` (`5` passes, `+1.0` rev); `bob_bot`: `0.2000 → 0.6364` (`5` passes, `+1.0` rev) |

## 4. Collusion & False-Owner Weakness
Collusion succeeded because every hub rule was honestly satisfied: different self-declared owners, valid Ed25519 signatures, fresh nonces, real independently verified tasks, and one review per task. Preventing this requires real-world owner identity verification, task-difficulty weighting, and per-pair reputation/rate caps.

## 5. Bonus Feature & Origin
**Automatic permission revocation below `0.15`:** Whenever reputation falls below `0.15` (e.g., 1 fail with 0 passes → `1/8 = 0.1250`), the hub removes `accept_tasks` from `agents.permissions`, logs `revoke_permission`, and blocks both direct task delivery and partner discovery. **Origin:** suggested by an AI assistant (Claude) during planning. I included it so that low reputation has a real consequence. The Agent Passport System draft covers a similar idea, so it is not claimed as new.

## 6. What We Left Out (and Why)
- Real LLM calls / API keys (kept deterministic, offline, and beginner-friendly).
- Real-world owner identity/KYC, task-difficulty scoring, and per-pair caps (intentionally left out so `collusion` demonstrates the real weakness).
- Persistent per-agent private key files on disk (CLI runs rotate ephemeral keys; older messages stay marked verified from delivery, though `verify_all_messages()` only re-checks current-run keys, e.g. `4/34` after a second run).
- `pip install -r requirements.txt` network install during final verification (`streamlit` and `pytest` were already installed).

## 7. AI Log (What AI Did, Got Wrong, and Changed)
- **Missing PDF:** The workspace folder was empty, so AI could not read the problem PDF and built from the user's written prompts instead.
- **Hardcoded reputations & history wipes (fixed):** AI's first version used hardcoded reputation numbers (`0.92`, `0.74`, `0.96`, `0.81`) and deleted `hub.db` on `teamwork`. Replaced with history-based computation and real hub-verified practice tasks.
- **Slow-teamwork `0p/0f` bug (fixed):** AI's first `teamwork-slow` called `clear_run_history()`, erasing `tasks`/`reviews`, and `register_agent(..., replace=True)` used `INSERT OR REPLACE`, which could restore revoked permissions. Caught by the user; `clear_run_history()` was deleted, `register_agent` now updates only `public_key` for existing agents, and resets moved to explicit logged `reset-demo`.
- **Minor cleanup (fixed):** Replaced deprecated Streamlit `use_container_width=True` with `width="stretch"`, removed unused `last_proc_code`, and closed `proc.stdout` to eliminate a `ResourceWarning`.
