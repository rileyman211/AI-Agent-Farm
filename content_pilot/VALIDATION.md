# v0.4 validation

92 full-suite tests passed on the V0.14 core plus content extension. Seven new calendar tests cover timezone normalization, same-instant deduplication, due boundaries, simulation rejection, required timezone offsets, revision checks, rescheduling/cancellation audit history, matched and mismatched publication reports, repeat reporting, restart persistence, spreadsheet-safe CSV and collision rollback.

The isolated protected HTTP proof passed: authenticated prepared-input routing, six research inputs, review gate, rejection of preparation before approval, approved local export, simulation scheduling/reporting rejection and calendar CSV. Reproduce with `python3 tools/prove_content_v04.py`. Test data stays in temporary copies.

Python compilation and frontend JavaScript syntax checks passed. Final archive integrity and manifest hashes were verified when packaging.

Positive calendar flows use deterministic nonsimulation unit fixtures. No live-provider generation, Windows execution, browser visual review, automatic publishing, affiliate enrollment or account operation is claimed.