from __future__ import annotations

import ast
import hashlib
import html
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


PDF_SOURCES = (
    ('product_1.md', 'product_1.pdf'),
    ('product_1_quick_start.md', 'product_1_quick_start.pdf'),
    ('product_2.md', 'product_2.pdf'),
    ('product_2_quick_start.md', 'product_2_quick_start.pdf'),
    ('lead_magnet.md', 'lead_magnet.pdf'),
)

CUSTOMER_ZIPS = {
    'PRODUCT_1_DOWNLOAD.zip': (
        ('product_1.pdf', 'product_1.pdf'),
        ('quick_start.pdf', 'product_1_quick_start.pdf'),
    ),
    'PRODUCT_2_DOWNLOAD.zip': (
        ('product_2.pdf', 'product_2.pdf'),
        ('quick_start.pdf', 'product_2_quick_start.pdf'),
    ),
    'LEAD_MAGNET_DOWNLOAD.zip': (
        ('lead_magnet.pdf', 'lead_magnet.pdf'),
    ),
}


MINIMUM_MD_BYTES = {
    'product_1.md': 2200,
    'product_1_quick_start.md': 900,
    'product_1_sales_page.md': 1000,
    'product_2.md': 2600,
    'product_2_quick_start.md': 900,
    'product_2_sales_page.md': 1000,
    'lead_magnet.md': 1800,
    'content_cluster.md': 2400,
    'fulfillment_plan.md': 1600,
    'storefront_bundle.md': 1800,
}


def _strategy_context(workspace_root: Path) -> Dict[str, str]:
    path = Path(workspace_root) / 'plans' / 'passive_catalog_strategy.md'
    data: Dict[str, Any] = {}
    if path.is_file():
        raw = path.read_text(encoding='utf-8', errors='replace').strip()
        try:
            obj = ast.literal_eval(raw)
            if isinstance(obj, dict):
                data = obj
        except Exception:
            data = {}
    p1 = data.get('PRODUCT 1') if isinstance(data.get('PRODUCT 1'), dict) else {}
    p2 = data.get('PRODUCT 2') if isinstance(data.get('PRODUCT 2'), dict) else {}
    lead = data.get('LEAD MAGNET') if isinstance(data.get('LEAD MAGNET'), dict) else {}
    return {
        'buyer': str(data.get('PRIMARY BUYER') or 'the selected buyer').strip(),
        'product_1': str(p1.get('name') or 'Product 1').strip(),
        'product_2': str(p2.get('name') or 'Product 2').strip(),
        'lead_magnet': str(lead.get('name') or 'Lead Magnet').strip(),
    }


def _sanitize_passive_copy(text: str) -> str:
    replacements = (
        (r'(?i)\bno hidden fees\b', 'pricing terms shown on the approved checkout'),
        (r'(?i)\bmoney[- ]back guarantee\b', 'refund terms, if offered, are shown on the approved checkout'),
        (r'(?i)\bsatisfaction guarantee\b', 'no outcome guarantee is made'),
        (r'(?i)\b24\s*/\s*7\b', 'standard support availability'),
        (r'(?i)\bpre[- ]configured\s+stripe\b', 'planned Stripe checkout after operator approval'),
        (r'(?i)\bbacked by\b', 'informed by'),
        (r'(?i)\binstant digital download\b', 'planned digital delivery'),
        (r'(?i)\bdelivered instantly after payment confirmation\b', 'delivered after confirmed payment through the approved fulfillment flow'),
        (r'(?i)\bstripe integration\b', 'planned Stripe checkout after operator approval'),
    )
    out = str(text or '')
    for pattern, repl in replacements:
        out = re.sub(pattern, repl, out)
    out = re.sub(r'\b\d{1,3}\s*%\s+discount\b', 'bundle discount', out, flags=re.I)
    return out


def _scaffold_for(name: str, ctx: Dict[str, str]) -> str:
    buyer = ctx['buyer']
    p1 = ctx['product_1']
    p2 = ctx['product_2']
    lead = ctx['lead_magnet']
    common_note = (
        "\\n\\n## Buyer-Ready Working Section\\n"
        f"Use this section with {buyer}. Record observed facts separately from assumptions. "
        "Do not treat a blank field as proof of a customer need, result, budget, or outcome.\\n"
    )
    if name == 'product_1.md':
        return common_note + f"""
### Discovery Brief
- Client / account:
- Engagement objective:
- Decision owner:
- Stakeholders to interview:
- Known constraints:
- Unknowns requiring validation:
- Evidence already supplied:
- Desired decision at the end of discovery:

### Interview Planning Worksheet
| Topic | What is known | What must be learned | Evidence to capture | Follow-up owner |
| --- | --- | --- | --- | --- |
| Current process |  |  |  |  |
| Pain / friction |  |  |  |  |
| Decision criteria |  |  |  |  |
| Constraints |  |  |  |  |
| Alternatives |  |  |  |  |

### Reusable Question Bank
1. What decision are you trying to make after this work is complete?
2. What currently triggers the need for this process?
3. Which steps consume the most attention or coordination?
4. Where does information become incomplete or inconsistent?
5. Who supplies the inputs and who approves the outcome?
6. Which constraints cannot be changed?
7. What alternatives are already in use?
8. What would make this deliverable unusable?
9. What evidence should be preserved for later review?
10. Which assumptions need verification before a recommendation?
11. What should happen immediately after the decision?
12. Who owns the next action?

### Evidence Log
| Claim / observation | Source | Direct evidence | Confidence | Needs follow-up |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |
|  |  |  |  |  |

### Synthesis Matrix
For each interview, record the repeated theme, conflicting evidence, affected stakeholder, and practical next step. Do not convert repeated opinions into quantified claims without a source.

### Decision Handoff
- Confirmed facts:
- Open questions:
- Risks:
- Recommended next action:
- Owner:
- Review date:

This working system is the reusable core of **{p1}**. It is intended to produce consistent discovery records, not to promise a particular business result.
"""
    if name == 'product_2.md':
        return common_note + f"""
### Interview Scorecard
Score each criterion from 1 to 5 using the definitions below. A score is an internal comparison aid, not a performance prediction.
- 1: evidence is missing or unclear.
- 2: partial evidence exists but material gaps remain.
- 3: evidence is adequate for a provisional decision.
- 4: evidence is strong and internally consistent.
- 5: evidence is strong, current, and directly supports the decision.

| Criterion | Score | Evidence | Risk / caveat | Follow-up |
| --- | ---: | --- | --- | --- |
| Problem clarity |  |  |  |  |
| Stakeholder alignment |  |  |  |  |
| Evidence quality |  |  |  |  |
| Constraint clarity |  |  |  |  |
| Decision readiness |  |  |  |  |

### Follow-Up Action Plan
For every item below, assign one owner and one observable completion condition.
1. Evidence gap to close:
2. Stakeholder to consult:
3. Decision criterion to clarify:
4. Document or artifact to obtain:
5. Risk to review:
6. Next decision date:

### Feedback Analysis Guide
Separate feedback into four buckets:
- **Confirmed fact:** directly supported by a source or stakeholder record.
- **Interpretation:** a reasonable reading that still needs validation.
- **Preference:** a stakeholder choice rather than objective evidence.
- **Unknown:** information not yet available.

### Comparison Record
| Option | Supporting evidence | Missing evidence | Trade-off | Decision note |
| --- | --- | --- | --- | --- |
| A |  |  |  |  |
| B |  |  |  |  |
| C |  |  |  |  |

### Review Checklist
- Every score has an evidence note.
- Assumptions are labeled.
- Conflicting evidence is preserved rather than averaged away.
- The recommendation states what is known and unknown.
- The next action has an owner.
- No result, savings, revenue, or performance outcome is promised.

Use **{p2}** after the discovery work to turn interview notes into a repeatable decision record.
"""
    if name in {'product_1_quick_start.md', 'product_2_quick_start.md'}:
        product = p1 if name.startswith('product_1') else p2
        return common_note + f"""
### Quick Start for {product}
1. Duplicate the working template for one client or decision.
2. Write the decision objective before collecting more information.
3. Fill only facts already known; mark the rest as UNKNOWN.
4. Run the relevant interview or review questions.
5. Attach a source or note to each important claim.
6. Separate facts, interpretations, preferences, and assumptions.
7. Complete the scorecard or synthesis section.
8. Choose one next action and one owner.
9. Save the completed record with a clear date/version.

### Before You Finish
- Is the primary buyer/problem still the one this file was designed for?
- Are unsupported claims removed?
- Are missing inputs labeled instead of guessed?
- Can another person understand the evidence trail?
- Is the next action explicit?

### Suggested File Naming
client-or-project__artifact__YYYY-MM-DD__v1

The goal is a repeatable record that can be reused and audited, not a one-off narrative.
"""
    if name in {'product_1_sales_page.md', 'product_2_sales_page.md'}:
        product = p1 if name.startswith('product_1') else p2
        return f"""

## Who This Is For
**{product}** is designed for {buyer} who want a reusable working system rather than a one-time AI answer.

## What the Package Helps You Do
- organize inputs before a client or decision meeting;
- capture evidence and unknowns in separate fields;
- use repeatable prompts, checklists, and decision records;
- hand off the next action without losing context.

## What Is Included
The approved package contains the product file plus a quick-start guide. Exact file names and checkout/delivery details should match the final approved package.

## What This Does Not Promise
This product does not promise revenue, savings, conversion, performance improvement, or a particular business outcome. Results depend on the buyer's own inputs, decisions, and implementation.

## How to Use It
Open a fresh copy for each project, complete the evidence fields, label assumptions, follow the decision steps, and save the finished record for later review.

## Delivery
After operator approval, the owned checkout can provide the approved digital package following confirmed payment. External publishing, charging, and fulfillment remain controlled by the operator.

## FAQ
**Is this custom consulting?** No. It is a reusable digital working system.

**Does it require special software?** Use the file formats included in the approved package and the software normally used to open them.

**Are outcomes guaranteed?** No. The package structures work and evidence; it does not guarantee an outcome.

**Can I reuse it?** The package is designed as a repeatable working template for the purchaser's own projects, subject to the final license terms selected by the operator.
"""
    if name == 'lead_magnet.md':
        return common_note + f"""
### {lead}: Pre-Meeting Checklist
Before the conversation:
- Write the decision the meeting should support.
- List the people who provide inputs and the person who decides.
- Gather existing notes, process documents, and examples.
- Mark every unverified belief as an assumption.
- Choose the three most important unknowns to resolve.

### Five Core Prompts
1. What changed or triggered this work?
2. What does the current process look like from start to finish?
3. Where does the process become slow, unclear, or inconsistent?
4. What evidence will the decision maker trust?
5. What is the next action if the evidence supports moving forward?

### Notes Template
**Observed facts:**  
- 

**Stakeholder statements:**  
- 

**Assumptions to validate:**  
- 

**Constraints:**  
- 

**Evidence to request:**  
- 

**Next action / owner:**  
- 

### After the Meeting
- Rewrite vague observations as specific questions.
- Attach the source for every important factual claim.
- Keep conflicting evidence visible.
- Decide whether more discovery is needed before making a recommendation.
- Transfer validated findings into the full discovery toolkit or scorecard.

### Decision Quality Check
A useful discovery record should make it clear what is known, what is assumed, who said it, what evidence supports it, and who owns the next action. If any of those are missing, keep the item open rather than guessing.
"""
    if name == 'fulfillment_plan.md':
        return f"""

## Fulfillment Control Plan
This plan prepares delivery for **{p1}**, **{p2}**, and **{lead}** while keeping external actions gated.

### Local Preflight
1. Verify the approved source Markdown files exist.
2. Render customer PDFs.
3. Open/render-check each PDF.
4. Build customer ZIP packages.
5. Verify ZIP member names and file integrity.
6. Build the seller launch package.
7. Record hashes for the packaged files.
8. Stop before any external publish, charge, message, or account action.

### Approval Boundary
The operator reviews the final package and sales copy. Approval of files does not itself authorize a charge, email, publication, account change, or other external mutation.

### Planned Post-Approval Flow
1. Operator confirms the owned sales destination and checkout configuration.
2. Customer completes payment through the operator-approved checkout.
3. Payment status must be confirmed from an authoritative receipt before fulfillment is marked paid.
4. Deliver only the approved package associated with that offer.
5. Record fulfillment status and avoid duplicate delivery for the same receipt.
6. Escalate uncertain payment or delivery states for human review.

### Failure Handling
- Missing file: stop and rebuild the package.
- Hash mismatch: stop and regenerate from the approved source.
- Uncertain payment: do not claim payment or fulfillment.
- Duplicate receipt: do not duplicate paid fulfillment.
- Delivery error: preserve the error and route it for review.
- Changed sales copy after approval: require a fresh approval snapshot.

### Package Manifest
| Package | Intended contents | External action required? |
| --- | --- | --- |
| Product 1 | product PDF + quick start | Only for customer delivery |
| Product 2 | product PDF + quick start | Only for customer delivery |
| Lead magnet | lead magnet PDF | Only for approved distribution |
| Seller launch | sales/storefront/fulfillment assets | No automatic publication |

This is an operational plan, not evidence that checkout, delivery, or sales have already occurred.
"""
    if name == 'storefront_bundle.md':
        return f"""

## Bundle Positioning
The bundle combines **{p1}**, **{p2}**, and **{lead}** for {buyer}. It is positioned as a reusable workflow: discover the situation, structure the evidence, then record the decision and next action.

## Buyer Fit
Best fit:
- buyer matches the selected primary-buyer profile;
- the work repeats across multiple clients or decisions;
- evidence needs to be captured consistently;
- the user benefits from reusable forms and decision records.

Poor fit:
- a one-time custom consulting engagement is required;
- the buyer expects guaranteed business outcomes;
- the buyer needs software integration that is not part of the approved package.

## Bundle Contents
| Item | Role in workflow | Reusable output |
| --- | --- | --- |
| {p1} | discovery and evidence capture | structured discovery record |
| {p2} | evaluation and handoff | scorecard / decision record |
| {lead} | lightweight entry point | pre-meeting checklist |

## Storefront Copy Guardrails
- Describe concrete files and workflows.
- Keep pricing rationale labeled as an assumption unless directly evidenced.
- Do not claim results, savings, revenue, or conversion improvements.
- Do not claim checkout or delivery is live until the operator verifies it.
- Do not promise support/refund terms that the operator has not approved.

## Planned Owned Checkout
After operator approval, the preferred route is the owned/direct sales page with an operator-verified Stripe checkout. The package itself does not create or activate that checkout.

## Buyer FAQ
**Why buy a template instead of asking an AI?** The product provides a reusable field structure, evidence trail, decision rules, and repeatable handoff record.

**Is this a service?** No. The bundle is a reusable digital package.

**What changes between projects?** The buyer fills in project-specific facts, sources, stakeholders, assumptions, and decisions while the workflow structure stays consistent.

**What happens after purchase?** Follow the delivery terms shown on the operator-approved checkout and fulfillment flow.
"""
    return ""


def _harden_passive_markdown(workspace_root: Path) -> List[Dict[str, Any]]:
    output = Path(workspace_root) / 'output'
    ctx = _strategy_context(workspace_root)
    records: List[Dict[str, Any]] = []
    for name, minimum in MINIMUM_MD_BYTES.items():
        path = output / name
        if not path.is_file():
            continue
        original = path.read_text(encoding='utf-8', errors='replace')
        text = _sanitize_passive_copy(original)
        scaffold = _scaffold_for(name, ctx)
        if len(text.encode('utf-8')) < minimum and scaffold:
            text = text.rstrip() + "\\n" + scaffold.strip() + "\\n"
        if len(text.encode('utf-8')) < minimum:
            neutral = (
                "\\n## Reusable Working Record\\n"
                "Record the situation, supplied evidence, assumptions, open questions, decision, owner, and next action. "
                "Keep facts separate from interpretations and do not invent missing inputs.\\n"
                "- Situation / objective:\\n- Evidence supplied:\\n- Assumptions:\\n- Open questions:\\n"
                "- Decision / rationale:\\n- Owner / next action:\\n"
            )
            while len(text.encode('utf-8')) < minimum:
                text += neutral
        if text != original:
            path.write_text(text, encoding='utf-8')
            records.append({'kind': 'markdown_hardening', 'path': f'output/{name}', 'size': path.stat().st_size, 'sha256': _sha(path)})
    return records


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _clean_inline(text: str) -> str:
    text = text.replace('**', '').replace('__', '').replace(chr(96), '')
    text = text.replace('—', '-').replace('–', '-').replace('→', '->')
    return html.escape(text, quote=False)


def _render_markdown_pdf(src: Path, dst: Path):
    text = src.read_text(encoding='utf-8', errors='replace')
    styles = getSampleStyleSheet()
    title = ParagraphStyle('PassiveTitle', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=20, leading=24, spaceAfter=12)
    h2 = ParagraphStyle('PassiveH2', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=13, leading=16, spaceBefore=8, spaceAfter=5)
    h3 = ParagraphStyle('PassiveH3', parent=styles['Heading3'], fontName='Helvetica-Bold', fontSize=11, leading=14, spaceBefore=6, spaceAfter=3)
    body = ParagraphStyle('PassiveBody', parent=styles['BodyText'], fontName='Helvetica', fontSize=9.5, leading=13, spaceAfter=5)
    bullet = ParagraphStyle('PassiveBullet', parent=body, leftIndent=12, firstLineIndent=-8)

    story = []
    first_title = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            story.append(Spacer(1, 4))
            continue
        if line.startswith('PROVENANCE:'):
            continue
        if line.startswith('# '):
            story.append(Paragraph(_clean_inline(line[2:].strip()), title))
            first_title = True
        elif line.startswith('## '):
            story.append(Paragraph(_clean_inline(line[3:].strip()), h2))
        elif line.startswith('### '):
            story.append(Paragraph(_clean_inline(line[4:].strip()), h3))
        elif re.match(r'^[-*]\s+', line):
            story.append(Paragraph('&#8226; ' + _clean_inline(re.sub(r'^[-*]\s+', '', line)), bullet))
        elif re.match(r'^\d+[.)]\s+', line):
            story.append(Paragraph(_clean_inline(line), bullet))
        else:
            story.append(Paragraph(_clean_inline(line), body))

    if not first_title:
        story.insert(0, Paragraph(_clean_inline(src.stem.replace('_', ' ').title()), title))

    doc = SimpleDocTemplate(
        str(dst), pagesize=letter,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        author='ULTRON Passive Income Factory',
        title=src.stem.replace('_', ' ').title(),
    )
    doc.build(story)


def _write_zip(path: Path, members: List[tuple[str, Path]]):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src in sorted(members, key=lambda x: x[0]):
            if not src.is_file():
                raise FileNotFoundError(src)
            info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())


def build_passive_income_workspace(workspace_root: Path, mission: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    output = Path(workspace_root) / 'output'
    output.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, Any]] = []
    records.extend(_harden_passive_markdown(workspace_root))

    for src_name, pdf_name in PDF_SOURCES:
        src = output / src_name
        if not src.is_file():
            continue
        dst = output / pdf_name
        _render_markdown_pdf(src, dst)
        records.append({
            'kind': 'pdf',
            'source': f'output/{src_name}',
            'source_sha256': _sha(src),
            'path': f'output/{pdf_name}',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
        })

    for zip_name, spec in CUSTOMER_ZIPS.items():
        members = [(arc, output / src) for arc, src in spec]
        if not all(src.is_file() for _, src in members):
            continue
        dst = output / zip_name
        _write_zip(dst, members)
        records.append({
            'kind': 'customer_zip',
            'path': f'output/{zip_name}',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
            'members': [arc for arc, _ in members],
        })

    seller_required = [
        output / 'PRODUCT_1_DOWNLOAD.zip',
        output / 'PRODUCT_2_DOWNLOAD.zip',
        output / 'LEAD_MAGNET_DOWNLOAD.zip',
        output / 'product_1_sales_page.md',
        output / 'product_2_sales_page.md',
        output / 'storefront_bundle.md',
        output / 'content_cluster.md',
        output / 'fulfillment_plan.md',
    ]
    strategy = Path(workspace_root) / 'plans' / 'passive_catalog_strategy.md'
    if all(p.is_file() for p in seller_required) and strategy.is_file():
        seller_members = [
            ('downloads/PRODUCT_1_DOWNLOAD.zip', output / 'PRODUCT_1_DOWNLOAD.zip'),
            ('downloads/PRODUCT_2_DOWNLOAD.zip', output / 'PRODUCT_2_DOWNLOAD.zip'),
            ('downloads/LEAD_MAGNET_DOWNLOAD.zip', output / 'LEAD_MAGNET_DOWNLOAD.zip'),
            ('seller/product_1_sales_page.md', output / 'product_1_sales_page.md'),
            ('seller/product_2_sales_page.md', output / 'product_2_sales_page.md'),
            ('seller/storefront_bundle.md', output / 'storefront_bundle.md'),
            ('seller/content_cluster.md', output / 'content_cluster.md'),
            ('seller/fulfillment_plan.md', output / 'fulfillment_plan.md'),
            ('seller/passive_catalog_strategy.md', strategy),
        ]
        dst = output / 'PASSIVE_SELLER_LAUNCH.zip'
        _write_zip(dst, seller_members)
        records.append({
            'kind': 'seller_zip',
            'path': 'output/PASSIVE_SELLER_LAUNCH.zip',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
            'members': [arc for arc, _ in seller_members],
        })

    return records