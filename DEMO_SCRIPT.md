# Demo Script (3–4 Minutes)

Total time: ~3.5 minutes. Have two things ready side by side:
- Browser open at **`http://localhost:8501`**
- Terminal open in **`c:\Users\satis\Downloads\Dumroo AI`**

---

### 1. Dashboard Overview & Agent Profiles (0:00–0:45)

1. **Screen:** Browser at `http://localhost:8501` (stay at top).  
   **Say:** *"This is my local multi-agent hub dashboard — every number in the header comes live from SQLite with zero API keys."*
2. **Scroll:** Scroll slightly down to **Agent Profiles & Permissions**.  
   **Say:** *"Each agent card shows its real owner, history-based reputation, status, Skills, and exact Can do and Cannot do lists from the hub."*
3. **Point to:** `writer_restricted` card.  
   **Say:** *"Notice `writer_restricted` has high reputation but `Draft worksheets` is under Cannot do, so it can never be picked to write the worksheet."*

### 2. Teamwork & Automatic Partner Choice (0:45–1:25)

4. **Terminal:** Run `python main.py teamwork`  
   **Say:** *"Here Planner, Writer, and Checker build a Class 8 linear equations worksheet using Ed25519-signed messages and one-time nonces."*
5. **Scroll / point in terminal:** `History-Based Reputations` section.  
   **Say:** *"Every score is computed from verified task history; the Planner skips `writer_restricted` and automatically picks `writer_pro` and `checker_senior`."*
6. **Terminal / editor:** Briefly open `worksheet.md`.  
   **Say:** *"All 8 equations were solved independently by the Checker and double-checked by substituting back into both sides."*

### 3. Security & Attack Demos (1:25–2:30)

7. **Terminal:** Run `python main.py impersonation`  
   **Say:** *"A forged key claiming to be `writer_pro` is rejected, and replaying a used nonce is blocked with zero reputation change."*
8. **Terminal:** Run `python main.py fake-reviews`  
   **Say:** *"Reviews need a real task between both agents, same-owner praise counts zero, valid outsider reviews add only 0.2 weight, and duplicates are rejected."*
9. **Terminal:** Run `python main.py bad-work`  
   **Say:** *"One wrong answer drops `shoddy_writer` from 0.2000 to 0.1250, automatically revokes `accept_tasks`, and blocks future assignments."*
10. **Terminal:** Run `python main.py collusion`  
    **Say:** *"Two accounts claiming different owners trade easy real tasks and reviews to hit 0.6364 — this succeeds on purpose to show the real false-owner limitation."*

### 4. Stop `writer_pro` Mid-Run & Resume All (2:30–3:25)

11. **Browser:** Scroll to the top of `http://localhost:8501` and click **Start Slow Teamwork (2s/step)**.  
    **Say:** *"This runs teamwork in a separate background process at 2 seconds per step so the dashboard never freezes."*
12. **Browser:** Scroll down to the `writer_pro` card and watch the status banner / Activity Timeline; **immediately** click **Stop** on `writer_pro` right after `choose_partner` picks it (or within the first 2 seconds, before it drafts).  
    **Say:** *"I'm stopping `writer_pro` before it drafts — because the stop flag lives in `hub.db`, the separate process halts immediately and accepts no result from it."*
13. **Browser:** Scroll down to **Activity Timeline** and toggle **Show blocked actions only**.  
    **Say:** *"Every blocked action is highlighted in red with the exact reason, confirming `writer_pro` was stopped mid-run."*
14. **Browser:** Scroll back to the top and click **Resume All**.  
    **Say:** *"Resume All clears every stop flag in `hub.db` so the agents can return to Active status."*

### 5. Wrap-Up (3:25–3:50)

15. **Terminal:** Run `pytest -v`  
    **Say:** *"All 10 tests pass, including history persistence and stopping `writer_pro` after slow teamwork starts."*
16. **Show:** `SUBMISSION.pdf` (one-page A4 summary).  
    **Say:** *"Everything — design, real attack outputs, the collusion weakness, and our AI log — is summarized on this single page."*
