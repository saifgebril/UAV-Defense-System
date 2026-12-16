# For Belal: mission impact findings (branch 09-SaifGebril, 16 Dec 2026)

Your code in `vendor/mission_impact` was **not edited** (repo rule 1).

## One issue
| ID | Problem | Evidence | Suggestion |
|---|---|---|---|
| V-5 | The classifier knows 6 alert types (jump, EKF divergence, link loss, GPS lost, invalid fix, course deviation). Alerts from **R2 (speed mismatch), R4 (vertical), R7 (attitude), slow drift and the ML model** all get the generic sentence "Alert may affect the mission near ...". | `impact.py` lines 5-12 (`_TYPES`), and the backend's hint table in `src/ares_backend/adapters.py` `RULE_TYPE_HINT`. | Add templates for these types. We deliberately did not map them to one of your existing 6 types, because that would print a wrong sentence (for example, calling a wind-caused R2 a "GPS jump"). |

## Related SRS point
SRS FR-36 says the impact type is chosen "solely from rule_id, no keyword matching". In practice your classifier matches keywords, and the backend passes keyword hints per rule_id. We propose rewording FR-36 to describe that, unless you'd rather switch to rule_id-based selection (it would be cleaner).

Once you add templates, tell Saif or Tamer which rule_id should map to which type, and we'll add it to `RULE_TYPE_HINT`.
