# ULTRON agent review — 2026-10-23

## What the evidence establishes

This review inspected the five configured safety roles, their delivered prompts,
all 23 workflow definitions and 23 specialization pools. The repaired workflows
have 123 stage-role pairs: ORACLE 25, VECTOR 24, FORGE 25, WATCHDOG 28 and
SHIPPING 21. The 152 configured slots are logical identities; physical model
concurrency is configured separately at two. Every pool currently names
`qwen3:8b`. That configuration does not prove that a model is installed, running,
appropriate for every specialty, or producing useful real work.

No installed Windows mission history or native acceptance report was available.
The earlier terminal attempts stopped before extraction because the downloaded
ZIP was absent. There are therefore no defensible live agent scores, success
rates, speed rankings, revenue claims or uptime measurements from this review.
Cloud fixture results below measure engineering behavior, not live-model quality.

The previous 995-test baseline included deliberate safety refusals. In particular,
`tests/test_revenue.py` accepts a simulated revenue mission failing at its QA
revision limit when required files are absent. Existing demand-factory tests use
a fake engine and precreated ranking files. Those tests protect their stated
boundaries; they did not establish productive end-to-end agent performance.

## Findings and repairs

| Role or bridge | Verified problem | Repair and remaining acceptance |
| --- | --- | --- |
| ORACLE | Buyer verification needed `plans/`; adversarial critique needed `plans/` and `output/`, but the role could not read those physical files. | Add mission-workspace read access to plans/output. Writes remain intelligence-only; host metadata remains inaccessible. Prompt asks for supporting observations, source paths/URLs, known checked dates and uncertainty, and challenges upstream conclusions. Real research quality remains unmeasured. |
| VECTOR | Revision planning could not read the production draft. Demand ranking instructed it to write `output/`, which its role correctly rejected. | Add output read access, retain plans-only writes, and route demand artifact creation through FORGE. Prompt names file-level dependencies and checkable acceptance criteria. |
| FORGE | Revenue production did not request `output/outreach_draft_v1.md`, while the rewrite stage required it. | Request the exact v1 artifact and name downstream inputs explicitly. Revision instructions preserve correct material and address specific QA findings. Actual engine tests trace production → strategy → rewrite → critique through physical files. |
| WATCHDOG | A syntactically complete JSON PASS could come from an Ollama generation marked incomplete or length-limited. | Reject explicit incomplete/non-stop completions before writes/tools/QA, retaining observed token usage. Prompt requires criterion/file/evidence/correction for revisions. This does not prove that a provider retained or understood its full input context. |
| SHIPPING | Generic prompts advertised tools without current grant information; its denied network capability was not enforced by the engine host-tool dispatch. | Deliver the current host tool list; deny SHIPPING network requests before the broker and journal the denial. Keep packaging, proposed action and verified delivery receipt distinct. Native provider tool enforcement remains a separate provider-grant concern. |
| Demand handoff | Both exact old demand workflows fail at rank with an out-of-scope VECTOR output write. | VECTOR saves ranking JSON under plans; FORGE creates the established output filename; WATCHDOG reads both. Host QA compares canonical JSON, rejecting missing, changed, malformed, non-object or nonfinite content and preserving boolean/number distinctions. No schedule is enabled or business action performed. |
| Memory wording | Prompts called all remembered lessons approved/shipped, although local/internal missions may complete without shipping or human approval. | Describe prior completed-mission lessons accurately; memory is not current evidence or proof of human approval. Memory admission policy is unchanged. |
| Missing reference | Revenue approval instructions and outreach config referenced absent `config/price_marketing_revision_system.json`. | Use the existing revenue workflow's revision contract and current outreach policy. Verify all 15 explicit project-file references across the 20 referencing stages resolve. File existence does not establish delivery to the model. |

All five role prompts also distinguish untrusted source/upstream content from
role/tool/approval authority, keep useful handoffs in permitted files, and require
an explicit missing-input blocker rather than guessed configuration or facts.
Prompt instructions supplement host checks; they are not an OS sandbox or proof
of model compliance.

## Open bridges that matter next

1. **Provider input capacity (ENG-028).** A loopback probe sent 77,518 prompt
   characters with `num_ctx=64`, then accepted its fixture stop/PASS. This proves
   that admission is absent, not that a real model truncated that request. The
   current 120,000-character review allowance can exceed Ollama's configured
   context. Implement a tested per-model context policy with output reserve and
   an honest decomposition blocker; do not assume bytes/4 is an exact tokenizer
   or automatically enlarge memory/model use. Output completion rejection is
   repaired; input capacity remains open.
2. **Referenced policy delivery.** Twenty stages name project configs/docs.
   NORMAL roles receive bounded workspace snapshots and no host filesystem tools;
   naming a project file does not supply it. Add bounded, explicit, immutable
   policy snapshots under `input/` with source hashes and revision rules. Do not
   expose arbitrary project files or secrets, grant broad machine access, or
   claim the current handoff fixtures validate policy compliance.
3. **Real quality acceptance.** Run a small authorized sample for each role with
   known sources, independently judged outputs, actual files, QA revision counts,
   observed token use and latency. Preserve separate simulated/live cohorts and
   distinguish successful stage completion from useful deliverables. No paid
   model trial or automatic model download is authorized by this review.
4. **Installed source and transport.** Windows version and native test execution
   remain unverified. New source changes do not install themselves. Read-only
   inspection and isolated terminal tests precede any separately tested update;
   active jobs must not be disrupted.

## Free control options checked against official documentation

| Option | Cost and fit | Actual connection requirement |
| --- | --- | --- |
| Local PowerShell | Already present on the PC; no Desktop Commander call quota. Best immediate route for isolated Windows tests. | Riley runs commands locally and returns the summary. This chat has no direct terminal access solely because PowerShell exists. |
| Windows OpenSSH | Open-source Windows optional feature. Best terminal transport for routine file/test commands once configured. | A running SSH server, authenticated identity and reachable private network/address. Windows PowerShell 5.1 can call `ssh.exe`; `Enter-PSSession -HostName` requires newer PowerShell and SSH subsystem configuration. |
| Desktop Commander local MCP | Official pricing calls local MCP free/open source, with no account or monthly limit. Hosted Remote MCP has a separate free quota, currently 10,000 calls/month. | A compatible local MCP client. This does not attach the PC to this cloud chat; the client/model may have separate costs. |
| RustDesk Server OSS | Free/open-source self-hosted backend. Useful for human visual desktop access; server/network resources remain your responsibility. | A reachable host/relay and client setup. It does not automatically expose an agent terminal tool; Pro admin/API features are separate. |

Tailscale Personal is another possible private-network component, but its free
plan is for non-commercial use. Do not assume it covers business ULTRON usage.
The current cloud policy has no configured VPN or TCP grants, so PC installation
alone would not create a cloud-to-PC bridge. No transport was installed or
connected during this review.

Official references, checked 2026-10-23:

- <https://learn.microsoft.com/en-us/windows-server/administration/OpenSSH/openssh-overview>
- <https://learn.microsoft.com/en-us/powershell/scripting/security/remoting/ssh-remoting-in-powershell?view=powershell-7.5>
- <https://desktopcommander.app/pricing/>
- <https://desktopcommander.app/mcp/>
- <https://rustdesk.com/docs/en/self-host/rustdesk-server-oss/>
- <https://rustdesk.com/pricing/>
- <https://tailscale.com/pricing>

The Directory lookup skill was consulted first. Its CLI was unavailable and the
documented setup required installation/authentication; no undocumented lookup or
enrollment was attempted. The comparison uses the official references above.

## Evidence locations

Routine reports remain outside the checkout under
`/workspace/ultron-test-results/`: `agent-prompts-baseline.log`,
`agent-prompts-focused.log`, `agent-prompt-demand-baseline.json`,
`agent-prompt-demand-focused.log`, `agent-review-integration-focused.log`,
`ollama-completion-baseline.log`, `ollama-completion-focused.log` and
`ollama-context-admission-probe.json`. The checkpoint and completion ledger record
the final integration result and exact backed-up revision.
