# Host-observed provider-call timing

Each returned provider result now carries `host_timing` in its durable
`steps[].provider_calls[]` usage record:

```json
{"clock": "monotonic_ns", "scope": "provider.generate", "elapsed_ns": 1250000}
```

The host samples its monotonic clock immediately before `provider.generate` and
immediately after return or an exception. The interval includes everything done
inside that method: metadata checks, transport, waiting, generation, response
decoding and any provider-side tool lifecycle. It excludes prompt preparation,
post-call policy verification, state persistence and subsequent host actions.
It is caller-observed elapsed time, not model-only inference time, first-token
latency, hardware capacity or a throughput benchmark. Provider-supplied timing
fields cannot set this host receipt.

Every syntax/scope/tool follow-up call has its own interval. An observed result
rejected by the provider or by post-call policy verification retains timing with
its returned usage. Cancellation and token-budget rejection also preserve the
already returned receipt before discarding actions. A refusal or transport
failure without an observed result does not manufacture a generation or a
zero-token usage record. Existing error/admission handling remains responsible
for those failures.

Elapsed values survive ordinary state reload. Old records without timing remain
unknown; no UTC stage duration or provider claim is substituted. A negative or
noninteger host interval is not persisted as a measured duration. No new model
call, model download, context growth, scheduling or runtime restart is part of
recording timing. Native source adoption and an observed useful real-model job
are still needed before this can support an actual mission performance claim.
