# Shared final-file contract for planning and production

VECTOR and FORGE now receive the loaded workflow's explicit final QA output
contract when one is declared: exact `required_text_outputs` paths, provenance
requirement and source-review requirement. The host renders this from the
validated QA stage. It is not inferred from a model summary or user-supplied
workspace note.

VECTOR uses the list to plan every required file and its dependencies. FORGE
uses it to preserve the complete intended output set while following the
current stage's assigned work. Intermediate production stages must not jump
ahead just because a later file appears in the final contract. A workflow that
does not declare final text outputs receives no invented file list.

ORACLE still gathers required sourced facts, WATCHDOG still reviews physical
content under its own host-delivered review contract, and SHIPPING still runs
only after fresh approval. The revision does not expand write paths, host tool
grants, external-action authority or SHIPPING network access. A plan or file
list cannot establish physical completion, useful quality, approval or delivery.

The same rendered contract counts in workflow context-floor checks before
mission creation and readiness, as well as in actual VECTOR/FORGE requests.
Full per-request admission still applies. If the additional necessary text does
not fit, the mission refuses without raising model context or deleting policy.
The known policy-heavy stages still require separate native calibration or a
tested bounded semantic protocol.

This is a source revision. It does not establish that the PC has adopted it or
that a real model has produced useful output. Installed work and active jobs
must be inspected through an authenticated local/native session before adoption.
