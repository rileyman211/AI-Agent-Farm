from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
)

NAVY = colors.HexColor("#0F172A")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
TEAL = colors.HexColor("#0EA5E9")
LIGHT = colors.HexColor("#F8FAFC")
WHITE = colors.white
GREEN = colors.HexColor("#16A34A")


def _styles():
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("title", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=NAVY, spaceAfter=8),
        "h1": ParagraphStyle("h1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=17, leading=20, textColor=NAVY, spaceBefore=8, spaceAfter=8),
        "h2": ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=SLATE, spaceBefore=8, spaceAfter=5),
        "body": ParagraphStyle("body", parent=styles["BodyText"], fontName="Helvetica", fontSize=10.5, leading=14, textColor=SLATE, alignment=TA_LEFT),
        "small": ParagraphStyle("small", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.5, leading=11, textColor=MUTED),
        "white": ParagraphStyle("white", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=WHITE),
        "label": ParagraphStyle("label", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=9, leading=11, textColor=TEAL),
    }


def _header(story, title, subtitle):
    s = _styles()
    story.append(Paragraph(title, s["title"]))
    story.append(Paragraph(subtitle, s["body"]))
    story.append(Spacer(1, 0.16 * inch))
    story.append(Table(
        [[Paragraph("DEMONSTRATION SAMPLE - FICTIONAL / NON-CLIENT WORK", s["white"])]],
        colWidths=[7.0 * inch],
        style=TableStyle([
            ("BACKGROUND", (0,0), (-1,-1), NAVY),
            ("LEFTPADDING", (0,0), (-1,-1), 10),
            ("RIGHTPADDING", (0,0), (-1,-1), 10),
            ("TOPPADDING", (0,0), (-1,-1), 7),
            ("BOTTOMPADDING", (0,0), (-1,-1), 7),
        ])
    ))
    story.append(Spacer(1, 0.18 * inch))


def build_presentation_sample(path: Path):
    s = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=landscape(LETTER), rightMargin=36, leftMargin=36, topMargin=32, bottomMargin=32)
    story = []
    _header(story, "Presentation Polish Mini Sample", "A compact demonstration of hierarchy, pacing, spacing, and presentation QA. This is not prior client work.")

    story.append(Paragraph("1. Raw content block -> presentation-ready hierarchy", s["h1"]))
    raw = [
        [Paragraph("<b>RAW / BEFORE</b>", s["white"]), Paragraph("<b>POLISHED / AFTER</b>", s["white"])],
        [Paragraph("Q4 plan. We need to increase leads, improve conversion, grow recurring revenue, launch the partner channel, hire two people, and update our reporting. We are currently at 420 leads per month with 8.2% conversion and $118K MRR.", s["body"]),
         Paragraph("<b>Q4 GROWTH PLAN</b><br/><font size='18'>From activity to repeatable revenue</font><br/><br/><b>420</b> leads / month &nbsp;&nbsp; <b>8.2%</b> conversion &nbsp;&nbsp; <b>$118K</b> MRR<br/><br/><font color='#0EA5E9'><b>Three priorities</b></font><br/>1. Improve conversion before adding traffic.<br/>2. Launch partner channel with one repeatable offer.<br/>3. Tighten reporting around pipeline and recurring revenue.", s["body"])]
    ]
    t = Table(raw, colWidths=[4.65*inch, 5.25*inch], rowHeights=[0.35*inch, 3.1*inch])
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),
        ("BOX",(0,0),(-1,-1),0.7,colors.HexColor("#CBD5E1")),
        ("INNERGRID",(0,0),(-1,-1),0.4,colors.HexColor("#E2E8F0")),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),12),("RIGHTPADDING",(0,0),(-1,-1),12),
        ("TOPPADDING",(0,1),(-1,-1),14),
        ("BACKGROUND",(1,1),(1,1),LIGHT),
    ]))
    story.append(t)
    story.append(Spacer(1,0.18*inch))
    story.append(Paragraph("<b>What changed:</b> reduced density, established a headline hierarchy, promoted the three decision-driving metrics, and converted a list of tasks into a three-part narrative.", s["small"]))

    story.append(PageBreak())
    _header(story, "Presentation Polish Mini Sample", "Page 2 - consistency rules used across a deck.")
    story.append(Paragraph("2. Mini design system", s["h1"]))
    system = [
        [Paragraph("<b>Element</b>", s["white"]), Paragraph("<b>Rule</b>", s["white"]), Paragraph("<b>QA question</b>", s["white"])],
        ["Title", "One message per slide; 26-34 pt", "Can the point be understood in 3 seconds?"],
        ["Body", "10-18 words per visual block", "Is any paragraph doing the work of a diagram?"],
        ["Images", "One dominant crop; consistent corner/radius treatment", "Does the image add meaning rather than decoration?"],
        ["Spacing", "Use a repeatable 8/16/24/32 rhythm", "Are margins and alignments visibly consistent?"],
        ["Color", "One dark base + one accent + neutrals", "Is accent reserved for emphasis?"],
        ["Charts", "Remove nonessential lines/labels", "Does the chart answer one question?"],
    ]
    tab = Table(system, colWidths=[1.35*inch, 4.0*inch, 4.5*inch], repeatRows=1)
    tab.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),WHITE),
        ("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("FONTNAME",(0,1),(-1,-1),"Helvetica"),("FONTSIZE",(0,1),(-1,-1),9),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[WHITE,LIGHT]),
        ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),8),
        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
    ]))
    story.append(tab)
    story.append(Spacer(1,0.2*inch))
    story.append(Paragraph("This sample demonstrates the process ULTRON can support: content triage, structure, visual hierarchy, QA, and revision planning. Final client-facing creative choices remain tied to the client's real brand, content, and feedback.", s["small"]))
    doc.build(story)


def build_lead_research_sample(path: Path):
    s = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, rightMargin=36, leftMargin=36, topMargin=34, bottomMargin=34)
    story = []
    _header(story, "Lead Research QA Sample", "A fictional example showing the structure, verification fields, and QA discipline used for prospect research.")
    story.append(Paragraph("Sample schema", s["h1"]))
    body_cell = ParagraphStyle("leadcell", parent=s["small"], fontSize=7.6, leading=9.2, textColor=SLATE)
    rows = [
        [Paragraph("<b>Company</b>", s["white"]), Paragraph("<b>Decision-maker</b>", s["white"]), Paragraph("<b>Evidence</b>", s["white"]), Paragraph("<b>Contact</b>", s["white"]), Paragraph("<b>Confidence</b>", s["white"])],
        [Paragraph("Northstar Analytics (fictional)", body_cell), Paragraph("VP Growth", body_cell), Paragraph("Official leadership page + active campaign note", body_cell), Paragraph("Public business email if available", body_cell), Paragraph("High", body_cell)],
        [Paragraph("HarborOps (fictional)", body_cell), Paragraph("Founder", body_cell), Paragraph("Official team page + product site", body_cell), Paragraph("Public professional profile", body_cell), Paragraph("High", body_cell)],
        [Paragraph("CedarStack (fictional)", body_cell), Paragraph("Head of Marketing", body_cell), Paragraph("Role found; campaign evidence incomplete", body_cell), Paragraph("No contact added until verified", body_cell), Paragraph("Medium", body_cell)],
    ]
    t = Table(rows, colWidths=[1.48*inch,1.18*inch,2.12*inch,1.72*inch,0.88*inch], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),WHITE),
        ("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[WHITE,LIGHT]),
        ("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),8.2),
        ("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),
        ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6),
    ]))
    story.append(t)
    story.append(Spacer(1,0.18*inch))
    story.append(Paragraph("QA rules", s["h1"]))
    bullets = [
        "No guessed emails, titles, budgets, or campaign status.",
        "Record the source used to support each important field.",
        "Separate verified fields from inferred or missing fields.",
        "Deduplicate at company + decision-maker level.",
        "Use public professional contact information only.",
        "Flag stale or conflicting evidence instead of forcing a row to look complete.",
    ]
    for b in bullets:
        story.append(Paragraph("• " + b, s["body"]))
    story.append(Spacer(1,0.14*inch))
    story.append(Paragraph("Example deliverable note", s["h2"]))
    story.append(Paragraph("CedarStack is retained as a partial record because the decision-maker role is supportable, but the campaign evidence is incomplete. The correct action is to flag the row for verification rather than fabricate the missing proof.", s["body"]))
    story.append(PageBreak())
    _header(story, "Lead Research QA Sample", "Page 2 - workflow and acceptance criteria.")
    workflow = [
        ["Stage","Output","Acceptance check"],
        ["1. Criteria lock","Target market, role, geography, exclusions","Buyer criteria are explicit"],
        ["2. Discovery","Candidate company list","Source URL captured"],
        ["3. Decision-maker","Role/person match","Role supported by public source"],
        ["4. Contact","Public professional contact path","No private/sensitive data"],
        ["5. QA","Duplicates, stale records, contradictions","Uncertain fields flagged"],
        ["6. Delivery","CSV/Sheet-ready table + notes","Required columns complete or clearly marked"],
    ]
    t2 = Table(workflow, colWidths=[1.15*inch,2.65*inch,3.45*inch], repeatRows=1)
    t2.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),WHITE),
        ("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[WHITE,LIGHT]),
        ("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),9),
        ("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),
        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
    ]))
    story.append(t2)
    story.append(Spacer(1,0.18*inch))
    story.append(Paragraph("This is a demonstration of research structure and QA method, not a claim that these fictional companies or contacts are real client records.", s["small"]))
    doc.build(story)


def build_content_qa_sample(path: Path):
    s = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, rightMargin=40, leftMargin=40, topMargin=36, bottomMargin=36)
    story = []
    _header(story, "IT Marketing Content QA Sample", "A short fictional before/after showing editorial cleanup plus technical-risk flagging.")
    story.append(Paragraph("Before", s["h1"]))
    before = "Our managed IT solution guarantees zero downtime, completely prevents cyberattacks, and makes every network faster with no additional work from your team."
    story.append(Table([[Paragraph(before, s["body"])]], colWidths=[6.9*inch], style=TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#FFF7ED")),("BOX",(0,0),(-1,-1),0.7,colors.HexColor("#FDBA74")),
        ("LEFTPADDING",(0,0),(-1,-1),12),("RIGHTPADDING",(0,0),(-1,-1),12),("TOPPADDING",(0,0),(-1,-1),12),("BOTTOMPADDING",(0,0),(-1,-1),12),
    ])))
    story.append(Spacer(1,0.15*inch))
    story.append(Paragraph("After", s["h1"]))
    after = "Our managed IT services are designed to improve reliability, strengthen security practices, and reduce the operational burden on internal teams. Specific uptime, security, or performance claims should be supported by the service agreement, technical documentation, or other approved evidence."
    story.append(Table([[Paragraph(after, s["body"])]], colWidths=[6.9*inch], style=TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#F0FDF4")),("BOX",(0,0),(-1,-1),0.7,colors.HexColor("#86EFAC")),
        ("LEFTPADDING",(0,0),(-1,-1),12),("RIGHTPADDING",(0,0),(-1,-1),12),("TOPPADDING",(0,0),(-1,-1),12),("BOTTOMPADDING",(0,0),(-1,-1),12),
    ])))
    story.append(Spacer(1,0.2*inch))
    story.append(Paragraph("QA notes", s["h1"]))
    qa = [
        ["Issue","Action"],
        ["Unsupported guarantee","Removed absolute 'zero downtime' claim."],
        ["Security overclaim","Changed 'prevents cyberattacks' to supportable security-positioning language."],
        ["Performance overclaim","Removed blanket speed claim pending technical evidence."],
        ["Readability","Split three sweeping promises into a measured value statement + evidence requirement."],
    ]
    t = Table(qa, colWidths=[1.75*inch,5.15*inch], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),WHITE),
        ("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[WHITE,LIGHT]),("VALIGN",(0,0),(-1,-1),"TOP"),
        ("FONTSIZE",(0,0),(-1,-1),9),("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),
        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
    ]))
    story.append(t)
    story.append(PageBreak())
    _header(story, "IT Marketing Content QA Sample", "Page 2 - repeatable review checklist.")
    checklist = [
        ["Pass","What is checked"],
        ["Editorial","Grammar, clarity, repetition, sentence length, headings, formatting."],
        ["Marketing","Audience fit, CTA alignment, terminology, duplicated concepts, tone consistency."],
        ["Technical-risk","Security/compliance claims, guarantees, statistics, competitor comparisons, performance claims."],
        ["Evidence","Unsupported factual statements are flagged for source/SME confirmation instead of guessed."],
        ["Final QA","Clean read, consistency, unresolved questions, and concise change log."],
    ]
    t2 = Table(checklist, colWidths=[1.25*inch,5.65*inch], repeatRows=1)
    t2.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),WHITE),
        ("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[WHITE,LIGHT]),("VALIGN",(0,0),(-1,-1),"TOP"),
        ("FONTSIZE",(0,0),(-1,-1),9),("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),
        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
    ]))
    story.append(t2)
    story.append(Spacer(1,0.2*inch))
    story.append(Paragraph("This sample shows the QA process only. It does not claim prior work for a specific IT/MSP client or technical certifications.", s["small"]))
    doc.build(story)


def build_all(out_dir: Path):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "presentation_polish_demo.pdf": build_presentation_sample,
        "lead_research_qa_demo.pdf": build_lead_research_sample,
        "content_qa_demo.pdf": build_content_qa_sample,
    }
    out = []
    for name, fn in files.items():
        path = out_dir / name
        fn(path)
        out.append(path)
    return out


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    out_dir = root / "active_cash" / "samples"
    built = build_all(out_dir)
    for path in built:
        print(path.relative_to(root))
