# Demo video script (about 2 minutes)

Before recording:
- Press **Reset demo data**.
- Log two misses for Line 2, Station 7 first (say the scene 1 sentence twice and confirm),
  so the one you record is the third and triggers the quality hold recommendation.
- Wear headphones. Turn on **Add factory noise to the mic**.
- Record the whole browser window so the latency numbers and Agent actions panel are visible.

## Scene 1: on the line (about 60 seconds)

1. Supervisor (Hinglish, with a deliberate correction):
   "Line 2, station 8 pe... nahi, station 7 pe hinge bolt torque marking miss ho gaya."
   - Shows: code-switched speech, a mid-sentence correction, noise.
2. Agent explains the method and reaction plan and names **WI-L2-S07**, then reads back.
   - Point at the source chip and the "Read back, waiting for yes" entry.
3. Interrupt the agent while it is speaking: "Haan haan, log kar do."
   - Shows: barge-in. The reply stops and the records are saved.
4. Agent says the hold threshold is reached and asks about a quality hold. Say: "Haan, hold lagao."
   - Point at the three saved entries: deviation, recheck task, quality hold.

## Scene 2: daily meeting (about 50 seconds)

5. Manager (Marathi or Hindi): "Kal kaunse defects aur issues aaye, sabhi lines ke?"
   - Agent answers line by line and links Line 2's under-torqued bolts to the Station 7
     misses, with **8D-2025-014**. For Line 3 it says no task miss was logged.
6. Manager: "Line 2 ke liye countermeasure: station 7 ka poka-yoke counter check karo.
   Owner Line 2 supervisor, kal tak."
   - Agent reads back owner and due date. Say "Haan".
7. Open the **Review board** tab: yesterday's cards and the new records.

## Closing line (10 seconds)

"Every spoken announcement became an answer, a record and an action. Response time is on
screen, and every action shows the document it came from."

## Checklist against the PS 01 expected output

- [ ] Live voice with natural turn-taking and at least one interruption (steps 1 and 3)
- [ ] An interaction not in English, with background noise (steps 1 and 5)
- [ ] Grounded response tied to organisational information (WI and 8D document IDs)
- [ ] A real backend action from a spoken request (records in the Review board)
- [ ] Visible response latency (top-left numbers)
