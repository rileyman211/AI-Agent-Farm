r"""Price Marketing: deterministic three-PDF concept factory.

Builds editable-text PDF layouts from a source-checked input JSON and an authorized
photo supplied locally. Does not research prospects, grant image permissions,
publish content or send an email. Usage:

    python tools/price_asset_factory.py --spec tests/fixtures/price_le_sample.json \
        --photo C:\path\sewing_photo.jpg --output-dir output\price_le_preview

Requires reportlab, Pillow, pymupdf. Generated PDFs are draft concepts until
a person checks photographs, facts, text and permissions.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

NAVY = HexColor("#152D42")
INK = HexColor("#122238")
GOLD = HexColor("#D8A16E")
CREAM = HexColor("#F8F4ED")
MUTED = HexColor("#52606D")
PALE = HexColor("#EAF0F2")
WIDTH, HEIGHT = letter

def _paragraph(c, value, x, top, width, *, size=10, leading=13.6,
               color=INK, bold=False, max_height=None):
    if value is None:
        value = ""
    font = "Helvetica-Bold" if bold else "Helvetica"
    p = Paragraph(escape(str(value)).replace("\n", "<br/>"),
                  ParagraphStyle("x", fontName=font, fontSize=size,
                  leading=leading, textColor=color, alignment=TA_LEFT,
                  spaceAfter=0, spaceBefore=0))
    _, h = p.wrap(width, 900)
    if max_height is not None and h > max_height + 0.3:
        raise ValueError(f"Text exceeds designed area: {str(value)[:90]!r}, {h}>{max_height}")
    p.drawOn(c, x, top - h)
    return top - h

def _fill(c, x, y, w, h, color, radius=0):
    c.setFillColor(color)
    if radius:
        c.roundRect(x, y, w, h, radius, fill=1, stroke=0)
    else:
        c.rect(x, y, w, h, stroke=0, fill=1)

def _photo(c, filepath, x, y, w, h):
    im = Image.open(filepath)
    im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    iw, ih = im.size
    scale = max(w/iw, h/ih)
    dw, dh = iw*scale, ih*scale
    c.saveState()
    path = c.beginPath()
    path.rect(x, y, w, h)
    c.clipPath(path, fill=0, stroke=0)
    c.drawImage(ImageReader(im), x+(w-dw)/2, y+(h-dh)/2,
                width=dw, height=dh, mask="auto")
    c.restoreState()

def _small_label(c, label, x, top, color=GOLD):
    c.setFillColor(color)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, top, label.upper())

def _base(c, business, asset_type, *, internal=False):
    _fill(c, 0, 0, WIDTH, HEIGHT, white)
    _fill(c, 0, HEIGHT-74, WIDTH, 74, NAVY)
    c.setFillColor(HexColor("#F2D3AF"))
    c.setFont("Times-Bold", 23)
    c.drawString(36, HEIGHT-37, business["name"])
    c.setFillColor(white)
    c.setFont("Helvetica", 9)
    c.drawString(37, HEIGHT-55, business["type"].upper())
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(WIDTH-34, HEIGHT-32, business["phone"])
    c.setFont("Helvetica", 8)
    c.drawRightString(WIDTH-34, HEIGHT-48, business["city"])
    _fill(c, 0, 0, WIDTH, 43, NAVY)
    c.setFillColor(white)
    c.setFont("Helvetica", 8.5)
    c.drawString(36, 23, "DESIGN CONCEPT BY PRICE MARKETING")
    c.drawRightString(WIDTH-35, 23, "INTERNAL - DO NOT SEND" if internal else asset_type)
    return c

def _a(spec, photo, output):
    b = spec["business"]
    c = Canvas(str(output), pagesize=letter)
    c.setTitle(b["name"] + " - Asset A - Sales / Growth Plan")
    _base(c, b, "ASSET A / OWNER REVIEW")
    _fill(c, 0, 492, WIDTH, 226, CREAM)
    _photo(c, photo, 334, 492, 278, 226)
    _small_label(c, "Asset A  /  Owner-facing growth plan", 37, 694, NAVY)
    _paragraph(c, spec["asset_a"]["headline"], 36, 670, 286, size=22,
               leading=25.5, bold=True, max_height=105)
    _paragraph(c, spec["asset_a"]["subtitle"], 37, 570, 275,
               size=10, leading=14, max_height=68)
    _small_label(c, "Already working", 38, 468, NAVY)
    yy = 450
    for line in spec["asset_a"]["strengths"]:
        yy = _paragraph(c, "- " + line, 38, yy, 242, size=9.3, leading=12.3,
                        max_height=39) - 5
    _small_label(c, "Opportunity to test", 320, 468, NAVY)
    _paragraph(c, spec["asset_a"]["gap_hypothesis"], 320, 452, 250,
               size=9.4, leading=13, max_height=93)
    _fill(c, 30, 283, 552, 93, PALE, radius=9)
    _small_label(c, "Three growth moves", 42, 359, NAVY)
    for idx, item in enumerate(spec["asset_a"]["moves"]):
        x=42+idx*182
        c.setFillColor(GOLD)
        c.setFont("Times-Bold", 20)
        c.drawString(x, 326, f"0{idx+1}")
        _paragraph(c, item, x+35, 342, 133, size=8.7, leading=11.4,
                   max_height=55)
    _small_label(c, "30-day plan", 39, 262, NAVY)
    _small_label(c, "First project", 319, 262, NAVY)
    weeks = spec["asset_a"]["weeks"]
    yy=244
    for idx, action in enumerate(weeks):
        yy=_paragraph(c, f"Week {idx+1}: {action}", 39, yy, 253,
                      size=8.8, leading=11.8, max_height=30)-5
    _paragraph(c, spec["asset_a"]["first_project"], 319, 244, 255,
               size=10, leading=13.4, bold=True, max_height=45)
    _paragraph(c, spec["asset_a"]["offer"], 319, 192, 255,
               size=9.2, leading=12.6, max_height=48)
    _fill(c, 35, 69, 539, 47, CREAM, radius=7)
    _paragraph(c, spec["asset_a"]["impact"], 47, 106, 514,
               size=8.8, leading=11.2, max_height=37)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7.6)
    c.drawString(37, 54, "Proposal hypothesis; no outcome guarantee. Research sources in Asset C.")
    c.save()

def _b(spec, photo, output):
    b=spec["business"]
    c=Canvas(str(output),pagesize=letter)
    c.setTitle(b["name"] + " - Asset B - Customer Media Concept")
    _base(c,b,"ASSET B / CUSTOMER CONCEPT")
    _fill(c, 0, 388, WIDTH, 330, CREAM)
    _photo(c, photo, 282, 388, 330, 330)
    _small_label(c, b["type"] + "  /  " + b["city"], 37, 685, NAVY)
    _paragraph(c, spec["asset_b"]["headline"], 36, 652, 248,
               size=28, leading=33, bold=True, max_height=146)
    _paragraph(c, spec["asset_b"]["subheadline"], 37, 499, 237,
               size=10.8, leading=15.1, max_height=76)
    _fill(c, 36, 412, 227, 42, GOLD, radius=16)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 12)
    c.drawCentredString(149, 427, "CALL " + b["phone"])
    _small_label(c, "Simple first step", 35, 366, NAVY)
    for idx, item in enumerate(spec["asset_b"]["steps"]):
        x=36+idx*181
        _fill(c,x,261,167,86, PALE, radius=7)
        c.setFillColor(GOLD)
        c.setFont("Times-Bold", 17)
        c.drawString(x+12,320,str(idx+1).zfill(2))
        _paragraph(c,item,x+37,326,119,size=9.1,leading=12,max_height=51)
    _small_label(c,spec["asset_b"].get("section_label") or b["type"],36,232,NAVY)
    _paragraph(c,spec["asset_b"]["closing"],36,213,534,size=12,
               leading=16.5,bold=True,max_height=42)
    _paragraph(c, b["address"] + ", " + b["city"],36,159,523,
               size=10,leading=13.5,max_height=29)
    caption = (". Verified authorized photo of this business." if
               spec["photo"].get("depicts_real_business") is True else
               ". Illustrative source photograph; NOT this business.")
    _paragraph(c,"Photo: " + spec["photo"]["attribution"] + caption,
               36,119,530,size=7.4,leading=10,max_height=22)
    _paragraph(c,"Photo rights: " + spec["photo"]["license_or_permission"],
               36,99,530,size=7.1,leading=8.5,max_height=21)
    _paragraph(c,"Customer-facing private concept. Business approval required before public use.",
               36,82,530,size=7.6,leading=10,max_height=20)
    c.save()

def _c(spec, output):
    b=spec["business"]
    c=Canvas(str(output),pagesize=letter)
    c.setTitle(b["name"] + " - Asset C - Internal Personalized Pitch")
    _base(c,b,"ASSET C",internal=True)
    _fill(c, 30, 626, 552, 75, CREAM, radius=8)
    _small_label(c,"Asset C  /  Internal personalized pitch",43,678,NAVY)
    _paragraph(c,spec["asset_c"].get("lead_with") or "Lead with the verified first-project opportunity, not criticism of the business.",
               43,658,525,size=13.3,leading=17,bold=True,max_height=42)
    boxes=[
      ("Contact / identity",spec["asset_c"]["contact"]),
      ("What is already strong","; ".join(spec["asset_a"]["strengths"])),
      ("Opening line",spec["asset_c"]["opener"]),
      ("Three discovery questions"," / ".join(spec["asset_c"]["questions"])),
      ("Objections / responses"," / ".join(spec["asset_c"]["objections"])),
      ("Small next step",spec["asset_c"]["next_step"])
    ]
    for i,(name,body) in enumerate(boxes):
        col=i%2;row=i//2
        x=32+col*279;y=459-row*162
        _fill(c,x,y,265,150,PALE if row%2==0 else CREAM,radius=8)
        _small_label(c,name,x+12,y+128,NAVY)
        _paragraph(c,body,x+12,y+115,239,size=9.0,leading=12.1,max_height=102)
    _small_label(c,"Evidence / status",33,123,NAVY)
    _paragraph(c,"; ".join(spec["evidence"]),33,110,539,
               size=7.7,leading=10,max_height=46)
    _paragraph(c,"Do not send Asset C. Verify all decision-maker claims before outreach.",
               33,57,538,size=7.5,leading=10,max_height=15)
    c.save()

def build(spec_file, photo_file, out_dir):
    spec=json.loads(Path(spec_file).read_text(encoding="utf-8"))
    b=spec["business"]
    photo_info=spec["photo"]
    if not Path(photo_file).is_file():
        raise ValueError("Photo file not found. No unsourced fallback generated.")
    if photo_info.get("source_kind") not in ("licensed_stock","owner_provided","official_business","original_photo"):
        raise ValueError("Only evidence-backed real photography for this pilot.")
    if photo_info.get("depicts_real_business") is True and not photo_info.get("business_usage_permission"):
        raise ValueError("Actual-business depiction must have business usage permission.")
    if not photo_info.get("source_url") or not photo_info.get("license_or_permission"):
        raise ValueError("Photograph missing license/provenance.")
    for key in ["name","phone","address","city","type"]:
        if not str(b.get(key) or "").strip():
            raise ValueError(f"Business {key} missing")
    if not re.fullmatch(r"\d{3}-\d{3}-\d{4}",b["phone"]):
        raise ValueError("Phone format invalid")
    if len(spec["asset_a"]["moves"])!=3 or len(spec["asset_a"]["weeks"])!=4:
        raise ValueError("Asset A must have 3 moves / 4 weeks.")
    if len(spec["asset_b"]["steps"])!=3 or len(spec["asset_c"]["questions"])!=3:
        raise ValueError("B needs 3 steps and C needs 3 questions.")
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True)
    base=re.sub(r"[^A-Za-z0-9]+","_",b["name"]).strip("_")
    paths={
       "A":out/f"{base}_Asset_A_Sales_Growth_Plan.pdf",
       "B":out/f"{base}_Asset_B_Media_Piece.pdf",
       "C":out/f"{base}_Asset_C_Personalized_Pitch_INTERNAL.pdf"
    }
    _a(spec,photo_file,paths["A"])
    _b(spec,photo_file,paths["B"])
    _c(spec,paths["C"])
    import pymupdf
    from zipfile import ZipFile, ZIP_DEFLATED
    checks={}
    required={"A":["Three growth moves","30-day plan","Opportunity to test"],
              "B":[b["name"],b["phone"]],
              "C":["INTERNAL - DO NOT SEND","Evidence / status"]}
    for role,path in paths.items():
        doc=pymupdf.open(str(path))
        if len(doc)!=1:raise ValueError(f"{role}: expected 1 page")
        pg=doc[0]
        text=pg.get_text()
        for marker in required[role]:
            if marker.lower() not in text.lower():
                raise ValueError(f"{role}: missing required visible text {marker!r}")
        for block in pg.get_text("dict")["blocks"]:
            if block.get("type")!=0:continue
            x0,y0,x1,y1=block["bbox"]
            if x0 < -0.5 or y0 < -0.5 or x1>612.5 or y1>792.5:
                raise ValueError(f"{role}: out-of-page text detected")
        pix=pg.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False)
        png=path.with_suffix(".preview.png")
        pix.save(str(png))
        checks[role]={"pdf":str(path),"size_bytes":path.stat().st_size,
                      "render_preview":str(png),"page_count":len(doc),
                      "text_chars":len(text),"mechanical_check":"PASS"}
    media={"version":1,"prospects":[{"prospect_id":spec["prospect_id"],
       "visuals":[{"asset":role,"role":"hero","source_kind":photo_info["source_kind"],
       "source_url":photo_info["source_url"],
       "license_or_permission":photo_info["license_or_permission"],
       "depicts_real_business":bool(photo_info.get("depicts_real_business",False)),"approved_for_client_use":False,
       "visual_description":photo_info["description"],"file_path":str(photo_file)}
       for role in ("A","B")]}]}
    (out/"media_manifest.json").write_text(json.dumps(media,indent=2),encoding="utf-8")
    # The business-facing package deliberately excludes the internal intelligence brief.
    with ZipFile(out/f"{base}_Owner_Review_A_B_ONLY.zip", "w", ZIP_DEFLATED) as z:
        for role in ("A", "B"):
            z.write(paths[role], arcname=paths[role].name)
    (out/"qa_report.json").write_text(json.dumps({
       "status":"MECHANICAL_RENDER_PASS_VISUAL_AND_OWNER_APPROVAL_REQUIRED",
       "generated_at_utc":datetime.now(timezone.utc).isoformat(),
       "prospect_id":spec["prospect_id"],
       "files":checks,
       "outbound_attachment_paths":[str(paths["A"]),str(paths["B"])],
       "internal_only_path":str(paths["C"]),
       "no_email_sent":True,
       "note":"One-page real-text PDFs rendered/checked; a human must inspect image quality, legal photo attribution and accuracy before release."
    },indent=2),encoding="utf-8")
    print(json.dumps({"ok":True,"files":checks,"internal_only":"C","email_sent":False},indent=2))
    return paths

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--spec",required=True)
    ap.add_argument("--photo",required=True)
    ap.add_argument("--output-dir",required=True)
    args=ap.parse_args()
    build(args.spec,args.photo,args.output_dir)

if __name__=="__main__":
    main()
