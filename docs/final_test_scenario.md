Final test site drift simulator scenario

Status. Simulator only. Invented data only. No real equipment connection. No customer data. No production claim. No safety claim. No automatic execution.

Purpose. Show how an agent proposal in a multi site final test cell can compare sites before blaming the lot, preserve an evidence snapshot, route each decision to a named owner by decision type, default to a safe hold when views differ, expire approval when bound state changes, and record outcome plus root cause feedback.

Scenario. A simulated lot runs across four sites on one handler and one load board. Three sites stay near normal yield. One site shows a clear yield drop with a repeated bin pattern, rising contact resistance trend, high socket touchdown count, and longer time since cleaning.

Evidence snapshot. The record keeps lot identity, tester, handler, load board, kit, rule version, threshold version, test program version, site yield, bin pattern, contact resistance trend, socket touchdowns, lots since cleaning, retest yield, temperature, humidity, uncertainty, and missing evidence. A live data link alone is not enough.

Decision ownership. Quality owns lot disposition and hold release. Equipment owns hardware change, cleaning, and kit swap. Test owns program change, limits change, and cross setup check. The agent never picks the owner. If views differ, the safe default is hold for named owner review.

Approval. Approval binds to the snapshot digest. If kit, board, program, limits, hold status, or equipment state changes, the snapshot changes and approval no longer applies. Approval is single use in this scenario.

Outcome feedback. After the human decision, the simulator record adds outcome, real root cause, whether the proposal was right, whether evidence was enough, and what should change before any pilot discussion.

Cross setup branch. If monitoring finds no clear cause, the simulated lot can move to another setup where tester, handler, load board, socket, and kit differ. If the same site number still fails there, the scenario points toward the test program. If the weak result follows the original socket or board path, the scenario points toward hardware.

Limits. This is a small critique scenario for discussion. It does not prove final test diagnosis, equipment safety, production readiness, or pilot readiness. Any real pilot still needs written company approval, IT security review, legal review, customer consent where data belongs to a customer, offline anonymized review first, shadow mode second, read only access by default, data on site, clear scope, and an instant off switch.
