# Demo Script (3–4 Minutes)

Total time: ~3.5 minutes. Run from the project root folder.

---

### 1. Intro & Teamwork Run (0:00–0:45)

1. **Command:** `python main.py teamwork`  
   **Say:** *"This runs three agents — Planner, Writer, and Checker — using local SQLite, Ed25519 signatures, and zero API keys to build a verified Class 8 linear equations worksheet."*
2. **Point to:** the `History-Based Reputations` section in the terminal output.  
   **Say:** *"Every score comes from real verified practice tasks, and the Planner skips `writer_restricted` even with higher reputation because it lacks the `draft_worksheet` permission."*
3. **Open:** `worksheet.md`  
   **Say:** *"Here are all 8 equations, each solved independently by the Checker and double-checked by substitution."*

### 2. Attack Demos (0:45–2:00)

4. **Command:** `python main.py impersonation`  
   **Say:** *"A forged key claiming to be `writer_pro` is rejected, and replaying a valid message with a used nonce is blocked."*
5. **Command:** `python main.py fake-reviews`  
   **Say:** *"Reviews need a real task between both agents, same-owner reviews count zero, valid outsider reviews carry only 0.2 weight, and duplicates are rejected."*
6. **Command:** `python main.py bad-work`  
   **Say:** *"One wrong equation drops `shoddy_writer` from 0.2000 to 0.1250, which automatically revokes `accept_tasks` and blocks new assignments."*
7. **Command:** `python main.py collusion`  
   **Say:** *"Two accounts claiming different owners trade easy real tasks and reviews to jump to 0.6364 — this succeeds on purpose to show the real false-owner limitation."*

### 3. Live Dashboard & Mid-Run Stop (2:00–3:15)

8. **Command:** `streamlit run dashboard.py` (open `http://localhost:8501`)  
   **Say:** *"The dashboard reads live from `hub.db` and shows each agent's owner, reputation, status, and exact Can do and Cannot do permissions."*
9. **Click:** **Start Slow Teamwork (2s/step)**  
   **Say:** *"This starts a separate slow teamwork process without freezing the dashboard, while preserving all existing history."*
10. **Click:** **Stop** on `writer_pro` (or **Stop All**) while it is running  
    **Say:** *"The stop flag is saved in `hub.db`, so the other process halts immediately before accepting any result."*
11. **Toggle:** **Show blocked actions only** in the Activity Timeline  
    **Say:** *"Every blocked action is highlighted in red with the exact reason it was stopped."*
12. **Click:** **Resume All**  
    **Say:** *"Resuming clears the stop flags so agents can accept work again."*

### 4. Wrap-Up (3:15–3:40)

13. **Command:** `pytest -v`  
    **Say:** *"All 10 automated tests verify signatures, replay defense, review rules, penalties, history persistence, and stopping a writer mid-run."*
14. **Show:** `SUBMISSION.md`  
    **Say:** *"Everything — design, real attack outputs, the collusion weakness, and our AI log — is summarized on one page in `SUBMISSION.md`."*
