from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "config" / "active_cash_apply_queue.json"
OUT = ROOT / "active_cash" / "APPLY_NOW.html"


def proposal_text(path: Path) -> str:
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    headings = (
        "## Recommended proposal",
        "## Ready-to-submit proposal",
        "## Proposed application",
        "## Short version",
    )
    lower = text.lower()
    start = -1
    heading = ""
    for candidate in headings:
        idx = lower.find(candidate.lower())
        if idx >= 0 and (start < 0 or idx < start):
            start = idx
            heading = candidate
    if start < 0:
        return ""
    body_start = text.find("\n", start)
    if body_start < 0:
        return ""
    body_start += 1
    next_heading = re.search(r"(?m)^##\s+", text[body_start:])
    end = body_start + next_heading.start() if next_heading else len(text)
    body = text[body_start:end].strip()
    body = re.sub(r"(?m)^[-*]\s+", "- ", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body[:6000]


def cls(status: str) -> str:
    s = str(status or "").upper()
    if s == "APPLY_NOW":
        return "now"
    if "VERIFY" in s:
        return "verify"
    return "later"


def build():
    payload = json.loads(QUEUE.read_text(encoding="utf-8"))
    rows = sorted(payload.get("opportunities") or [], key=lambda x: int(x.get("rank") or 999))
    blocked_hosts = ("upwork.com", "fiverr.com", "etsy.com")
    cards = []
    for row in rows:
        role_url = str(row.get("url") or "").strip()
        host = (urlsplit(role_url).hostname or "").lower()
        if (not role_url.startswith("https://") or
                any(host == b or host.endswith("." + b) for b in blocked_hosts)):
            continue
        proposal_path = ROOT / str(row.get("proposal_file") or "")
        proposal = proposal_text(proposal_path)
        sample_rel = str(row.get("sample_file") or "")
        sample_href = ""
        if sample_rel:
            try:
                sample_href = Path(sample_rel).relative_to("active_cash").as_posix()
            except Exception:
                sample_href = sample_rel
        data_proposal = html.escape(proposal, quote=True)
        data_bid = html.escape(str(row.get("suggested_bid") or ""), quote=True)
        buttons = [
            f'<a class="btn primary" href="{html.escape(role_url, quote=True)}" target="_blank" rel="noopener">Recheck Job Page</a>',
            f'<button class="btn" type="button" data-copy="{data_proposal}">Copy Proposal</button>' if proposal else "",
            f'<button class="btn" type="button" data-copy="{data_bid}">Copy Bid</button>' if row.get("suggested_bid") else "",
            f'<a class="btn" href="{html.escape(sample_href, quote=True)}" target="_blank">Open Sample</a>' if sample_href else "",
            f'<a class="btn" href="{html.escape(str(row.get("proposal_file") or "").replace("active_cash/",""), quote=True)}" target="_blank">Open Proposal File</a>',
        ]
        cards.append(f"""<article class="card">
<div class="rank">#{int(row.get("rank") or 0)} · {html.escape(str(row.get("origin") or ""))}</div>
<span class="status {cls(str(row.get("status") or ""))}">{html.escape(str(row.get("status") or "").replace("_"," "))}</span>
<h2>{html.escape(str(row.get("title") or ""))}</h2>
<div class="meta">Observed: {html.escape(str(row.get("compensation") or ""))}</div>
<div class="bid">Suggested bid: {html.escape(str(row.get("suggested_bid") or ""))}</div>
<div class="note">{html.escape(str(row.get("current_check") or ""))}</div>
<div class="why"><b>Why:</b> {html.escape(str(row.get("why") or ""))}</div>
<div class="actions">{''.join(x for x in buttons if x)}</div>
<div class="gate"><b>Human gate:</b> {html.escape(str(row.get("human_gate") or ""))}</div>
</article>""")

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ULTRON - Tonight Cash Apply Now</title>
<style>
:root{{color-scheme:dark;--bg:#070b12;--panel:#0f1724;--line:#263244;--text:#eef4ff;--muted:#9fb0c6;--good:#35d07f;--warn:#ffbf4d}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,-apple-system,Segoe UI,Arial}}
main{{max-width:1180px;margin:auto;padding:28px}}.head{{display:flex;justify-content:space-between;gap:18px;align-items:flex-end;margin-bottom:22px}}
h1{{font-size:30px;margin:0}}p{{color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(345px,1fr));gap:14px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:17px}}.rank{{font-size:12px;color:var(--muted);letter-spacing:.08em}}
h2{{font-size:18px;margin:7px 0}}.meta{{font-size:13px;color:var(--muted);margin:6px 0}}.status{{display:inline-block;border-radius:999px;padding:4px 9px;font-size:11px;font-weight:800;letter-spacing:.04em}}
.now{{background:#123b28;color:#7cf0aa}}.verify{{background:#4a3513;color:#ffd477}}.later{{background:#2a3140;color:#b9c5d8}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;margin-top:13px}}.btn{{display:inline-block;text-decoration:none;color:#fff;border:1px solid #40516b;border-radius:9px;padding:8px 11px;background:#172233;cursor:pointer;font:inherit}}
.btn.primary{{background:#185c38;border-color:#287a4d}}.note,.why,.gate{{font-size:13px;color:var(--muted);margin-top:10px}}.gate{{border-top:1px solid var(--line);padding-top:10px}}
.bid{{font-weight:700}}.footer{{margin-top:26px;padding:15px;border:1px solid var(--line);border-radius:12px;color:var(--muted)}}
.toast{{position:fixed;right:18px;bottom:18px;background:#185c38;border:1px solid #35d07f;color:white;padding:10px 14px;border-radius:9px;opacity:0;pointer-events:none;transition:.2s}}
.toast.show{{opacity:1}}
</style>
</head>
<body><main>
<div class="head"><div><div class="rank">ULTRON // ACTIVE CASH // RAPID SUBMIT</div><h1>Tonight Cash - Apply Now</h1><p>ULTRON discoveries + live verification + proposal + bid + proof sample in one place. No application is submitted automatically.</p></div><div><span class="status now">CASH FIRST</span></div></div>
<div class="grid">{''.join(cards)}</div>
<div class="footer"><strong>Truth boundary:</strong> {html.escape(str(payload.get("truth_boundary") or ""))}</div>
</main>
<div id="toast" class="toast">Copied</div>
<script>
async function copyText(value){{
  if(!value) return;
  let ok=false;
  try{{await navigator.clipboard.writeText(value);ok=true;}}catch(e){{}}
  if(!ok){{
    const ta=document.createElement('textarea');ta.value=value;ta.style.position='fixed';ta.style.opacity='0';document.body.appendChild(ta);ta.focus();ta.select();
    try{{ok=document.execCommand('copy');}}catch(e){{}}document.body.removeChild(ta);
  }}
  const t=document.getElementById('toast');t.textContent=ok?'Copied':'Copy failed - open proposal file';t.classList.add('show');setTimeout(()=>t.classList.remove('show'),1200);
}}
document.addEventListener('click',e=>{{const b=e.target.closest('[data-copy]');if(b)copyText(b.getAttribute('data-copy'));}});
</script>
</body></html>"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    print(build().relative_to(ROOT))

# Offline artifact rebuild marker: current green head
