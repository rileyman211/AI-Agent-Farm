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
without JSON repairs retain their existing proof contract.

This fixes an evidence gap: a compact envelope-only repair could previously
produce a valid PASS while the host retained the earlier request's inspection
receipt. Other roles keep their existing compact syntax recovery.

Normal provider admission and usage/cancellation guards apply to every repair.
Oversized requests refuse before generation; review evidence is preserved and
model context is not increased. The malformed response excerpt remains bounded.
Already truncated or omitted source
text remains incomplete. Source drift still invalidates review and approval.
Host inclusion proves neither provider retention nor semantic model quality.

The 21 policy-heavy stages still exceed the unchanged conservative defaults.
This repair does not enable multipart QA, an installed/native runtime, an
approved customer package, publication or a sale.
