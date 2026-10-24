# Offline service-offer QA request candidates

The existing promo-copy draft packet can now be exported into lossless, bounded
request files. This is a mechanical prerequisite for a future multipart review
protocol. **It does not enable a runtime mission or establish semantic QA.**

From the source checkout, choose a new absolute directory outside the checkout:

```powershell
python -m tools.build_service_offer_qa_requests --output-dir C:\Users\Riley\Ultron-QA-Requests
python -m tools.build_service_offer_qa_requests --output-dir C:\Users\Riley\Ultron-QA-Requests --verify-only
```

The commands use local Python only. They neither contact a provider nor modify
an installed runtime. Existing directories and redirected destinations are
refused. The same commands work with an absolute cloud path on Linux. Do not
assume this directory already exists on the PC or that the PC has this revision.

Each request contains the current WATCHDOG role prompt and trusted QA stage
instructions, one **complete** required offer file, and one explicitly **partial**
policy fragment. Every policy byte is paired with every required output; UTF-8
codepoints are never bisected. The manifest records offsets, source and prompt
hashes, and the exact conservative admission receipt for each composed request.
All prompts must fit the unchanged default allocation before anything is written.
No tokenizer, hardware capacity, provider retention or actual usage is measured.

Verification recomputes the entire expected packet from current source. Missing,
changed or additional request files, altered manifests, workflow/role changes,
policy drift, or reviewed draft changes invalidate the old packet. Verification
can be run after process restart; no remembered in-process coverage is trusted.
These files are request candidates, not durable runtime inspection receipts.

Policy fragments can split a rule and its exception or dependency. Mechanical
byte coverage does not prove that independent fragment findings can be safely
combined. The packet omits dynamic mission evidence, briefs, tool results and
other runtime overhead. It cannot establish factual support, cross-file
consistency, owner approval or buyer usefulness. Its prompts explicitly prohibit
PASS and delivery approval. Do not feed this manifest into approval or shipping.

The runner still requires complete policies on each ordinary provider request,
and its existing one-request physical review proof remains unchanged. The known
21 policy-heavy stage refusals remain open. A later integrated protocol must
supply source evidence, handle rule dependencies and cross-file consistency,
aggregate actual findings fail-closed, bind mission/attempt/revision and all
current bytes, recover safely from cancellation/restart, and retain approval and
shipping fences before any runtime eligibility claim is justified.
