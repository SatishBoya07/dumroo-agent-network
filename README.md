# Dumroo AI — Multi-Agent Hub

Simple, zero-API-key Python demo of a multi-agent Hub backed by SQLite, Ed25519 signed messages with one-time nonces, history-based reputation, peer review rules, cross-process stop flags, and a Streamlit dashboard.

## Setup

Requires Python 3.10+.

```powershell
pip install -r requirements.txt
```

## Run Commands

Run the Class 8 linear equations worksheet teamwork (Planner, Writer, Checker):

```powershell
python main.py teamwork
```

Run the slow teamwork task (2 seconds per step, preserves existing history and honors stop flags):

```powershell
python main.py teamwork-slow
```

Run security & edge-case demos (each uses an isolated temporary database so `hub.db` history is never erased):

```powershell
python main.py impersonation
python main.py fake-reviews
python main.py bad-work
python main.py collusion
```

Explicitly clear demo history and stop flags (logged as `reset_demo_history`):

```powershell
python main.py reset-demo
```

Launch the Streamlit dashboard:

```powershell
streamlit run dashboard.py
```

Run all automated tests:

```powershell
pytest -v
```

## Files

- `ed25519_util.py` — pure-Python RFC 8032 Ed25519 keygen, signing, and verification.
- `hub.py` — SQLite hub (`hub.db`) with `agents`, `tasks`, `reviews`, `messages`, `used_nonces`, `stop_flags`, and `action_logs`.
- `agents.py` — `PlannerAgent`, `WriterAgent`, `CheckerAgent`, and independent linear equation solver (`Fraction` arithmetic, no `eval()`).
- `main.py` — CLI commands (`teamwork`, `teamwork-slow`, `impersonation`, `fake-reviews`, `bad-work`, `collusion`, `reset-demo`).
- `dashboard.py` — live Streamlit dashboard with agent profiles, action timeline, Stop/Resume per agent, Stop All, Resume All, and non-blocking slow teamwork launcher.
- `test_security_and_history.py` — pytest suite for impersonation, replay, self-review, bad work, and history persistence.
- `test_stop_flags.py` — cross-process stop flag tests, including stopping `writer_pro` mid-run and verifying no result is accepted.

## Reputation Rules

Computed strictly from stored SQLite history (never hardcoded):

```text
reputation = (effective_passes + 1) / (effective_passes + 3 * effective_fails + 5)
```

- Completed task pass/fail counts as `1.0`.
- Reviews require a completed task between the two agents, count once per `(task_id, reviewer)`, carry small weight (`0.2`), and count `0.0` when both agents share the same `owner`.
- Below `0.15`, the hub revokes `accept_tasks` and blocks task discovery and assignment.
- Running `teamwork` or `teamwork-slow` never erases history or restores revoked permissions; only `python main.py reset-demo` resets history (and logs the reset).
