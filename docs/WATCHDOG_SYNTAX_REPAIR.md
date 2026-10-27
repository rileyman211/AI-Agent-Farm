# WATCHDOG syntax recovery preserves review evidence

If WATCHDOG returns invalid JSON, each of its at most two syntax repairs retains
the complete semantic request that produced the invalid response: mission facts,
physical workspace snapshot, supplied source evidence, and the host-tool results
present in that request. Pinned policies retain the ordinary per-request guard.
The accepted review receipt hashes the final actual repair request. Each retry
uses the same original semantic input, without nesting earlier repair wrappers.

Repaired reviews carry a host-owned `json_repair_context_version: 1` receipt
marker. A saved QA attempt with recorded JSON repairs and no valid marker must
return to QA before approval or shipping, including after restart. Updating the
source cannot retroactively certify an older compact repair. Ordinary reviews
without JSON repairs do not require the syntax-repair marker; all saved QA
attempts must also meet the mission-binding requirement below.

This fixes an evidence gap: a compact envelope-only repair could previously
produce a valid PASS while the host retained the earlier request's inspection
receipt. Other roles keep their existing compact syntax recovery.

Normal provider admission and usage/cancellation guards apply to every repair.
Oversized requests refuse before generation; review evidence is preserved and
model context is not increased. The malformed response excerpt remains bounded.
Already truncated or omitted source
text remains incomplete. Source drift still invalidates review and approval.
Host inclusion proves neither provider retention nor semantic model quality.

Policy-heavy stage eligibility remains a separate gate under unchanged defaults.
This repair does not enable multipart QA, an installed/native runtime, an
approved customer package, publication or a sale.

Every host-created WATCHDOG review now binds the mission title, brief, workflow,
revision count and input/ingestion inventory through the existing context digest,
including workflows without full source-review requirements. A changed customer
requirement invalidates the saved proof before approval or shipping, even when
the physical deliverable bytes have not changed. Changes during generation cause
REVISE. Unchanged persisted proof remains valid; fresh QA can establish proof
for revised requirements. Legacy receipts without the mission digest require
fresh QA instead of being upgraded or approved automatically. Preview helpers
without a mission cannot establish a current approval/shipping proof.

This binding establishes which mission facts were supplied, not semantic
correctness, provider retention or a useful real-model mission. No model/context
settings or approval boundaries are relaxed.

The host receipt also binds the complete QA stage definition using a canonical
`stage_contract_sha256`. Changed instructions or routing invalidate saved proof
before approval/shipping even when the mission and file bytes are unchanged.
Mutating the captured stage definition during generation yields REVISE. If a
registry reload replaces the stage object instead, proof is rejected against the
new definition before approval/shipping; immediate in-call detection is not
claimed for that replacement. Equivalent dictionary key order does not invalidate
proof. Legacy receipts without this stage binding
require fresh QA; they are not upgraded or approved automatically. This verifies
the host stage contract, not all source-code policy or model comprehension.
