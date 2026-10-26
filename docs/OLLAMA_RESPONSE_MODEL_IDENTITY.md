# Ollama response model identity

The model checked with `/api/show` must agree with any model tag supplied by
the generation response. Tags are case sensitive; an omitted `:latest` is the
only normalized spelling. A different tag or a present invalid identity rejects
the returned content before action parsing, tool/file effects or QA decisions.
The rejection retains observed input/output usage and context-admission facts.

Both accepted and rejected calls retain bounded requested/response model labels
and an explicit identity status in durable usage receipts. Supplied identities
must be nonempty ASCII tokens of at most256characters without whitespace. A
rejected mismatch records the observed tag, not the requested tag, as its model.
Invalid supplied identities have no observed model label.

Older compatible endpoints may omit the model field. Their results remain
compatible, but carry RESPONSE_MODEL_MISSING with no verified tag match. In that
case the legacy model field remains the requested routing label, not evidence
of which model generated the output.

A matching tag is only a response-tag consistency check. It does not prove an
atomic model digest, tokenizer retention, native installation, useful model
output, or workflow eligibility. The21oversized policy-stage floors remain open.
No model is downloaded, no context or concurrency is increased, and no missing
identity is silently upgraded to verified identity.
