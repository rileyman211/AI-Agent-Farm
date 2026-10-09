#!/usr/bin/env python3
"""Build an original editable plumbing-marketing download; never publishes or charges."""
from __future__ import annotations

import argparse
import csv
import json
import textwrap
import zipfile
from html import escape
from pathlib import Path
from xml.etree import ElementTree
from PIL import Image, ImageDraw, ImageFont

PRODUCT = [
    ("DRAIN", "RUNNING SLOW?", "Schedule a professional drain assessment.",
     "A slow drain can interrupt your day. If you're noticing recurring drainage problems, ask a plumbing professional about an assessment."),
    ("WATER HEATER", "NEED ATTENTION?", "Ask about water-heater service options.",
     "Noticing changes in your hot water? Reach out to discuss service options and next steps for your water heater."),
    ("PLUMBING", "MAINTENANCE", "Plan ahead for routine service.",
     "Proactive plumbing maintenance can help you stay informed about your home's systems. Ask about available maintenance services."),
    ("KNOW YOUR", "SHUTOFF VALVE", "Find your main water shutoff location.",
     "Do you know where your home's main water shutoff valve is? Knowing its location can make it easier to respond to unexpected leaks."),
    ("LEAK", "CONCERNS?", "Get in touch for a service consultation.",
     "Seeing water where it shouldn't be? Document what you've noticed and contact a qualified plumbing professional for next steps."),
    ("READY FOR A", "FIXTURE UPDATE?", "Discuss fixtures and replacement options.",
     "Thinking about updating a kitchen or bathroom fixture? Share your goals with a plumbing professional to explore options."),
    ("WEEKEND", "HOME CHECK", "Notice drips, damp areas and changes.",
     "A simple weekend visual check around sinks and accessible piping may help you notice changes early. Avoid unsafe repairs and call a professional when needed."),
    ("SERVING OUR", "LOCAL AREA", "Ask about appointment availability.",
     "Looking for a plumber in your area? Contact [Business Name] with your location and the service you're considering."),
    ("YOUR HOME", "YOUR QUESTIONS", "Tell us what you're noticing.",
     "Have a question about an issue with your plumbing? Send the details to [Business Name] to discuss appropriate next steps."),
    ("THANK YOU", "FOR CHOOSING LOCAL", "Your neighborhood service team.",
     "We appreciate our local community. Thanks for considering independent local service providers for your next project."),
    ("PLANNING A", "BATHROOM PROJECT?", "Talk through your plumbing needs.",
     "Planning a bathroom improvement? Discuss fixture locations, plumbing needs, and what a qualified pro would need to review."),
    ("NEED TO", "BOOK A VISIT?", "Request service details today.",
     "Need assistance with plumbing at home or work? Contact [Business Name] to describe your concern and request available appointment options."),
]
COLORS = [
    ("#071B34", "#0F3150", "#14E2DF"), ("#0B2130", "#173C4D", "#36D8C3"),
    ("#12233A", "#27445C", "#FFC56B"), ("#0B1939", "#22345F", "#29D8EE")
]

def font(sz:int, bold:bool=False):
    names = ["C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["C:/Windows/Fonts/arial.ttf","DejaVuSans.ttf"]
    for name in names:
        try: return ImageFont.truetype(name, sz)
        except OSError: pass
    return ImageFont.load_default()

def design(idx, spec, width, height):
    a,b,accent = COLORS[idx%len(COLORS)]
    big = height > width
    upper = int(height * (.40 if big else .36))
    title_y = upper+int(height*.04)
    lines = [spec[0],spec[1]]
    title_size = 83 if big else 75
    desc_y = title_y + title_size*2 + int(height*.03)
    cta_y = min(height-260 if big else height-190, desc_y + (225 if big else 165))
    svg = [
       f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
       '<title>Editable original plumbing social post</title>',
       f'<rect width="{width}" height="{height}" fill="{a}"/>',
       f'<rect width="{width}" height="{upper}" fill="{b}"/>',
       f'<circle cx="{width-90}" cy="80" r="220" fill="{accent}" opacity=".13"/>',
       f'<circle cx="110" cy="{upper-35}" r="130" fill="{accent}" opacity=".10"/>',
       f'<path d="M 70 {upper-105} L 430 {upper-105}" stroke="{accent}" stroke-width="12"/>',
       f'<text x="75" y="130" font-family="Arial, sans-serif" font-size="36" font-weight="700" fill="{accent}">LOCAL PLUMBING CONTENT TEMPLATE</text>',
       f'<rect x="75" y="{title_y-66}" width="14" height="{2*title_size+25}" fill="{accent}"/>',
    ]
    for pos,line in enumerate(lines):
        svg.append(f'<text x="115" y="{title_y+pos*title_size}" font-size="{title_size}" font-weight="700" font-family="Arial, sans-serif" fill="#FFFFFF">{escape(line)}</text>')
    msg = spec[2]
    msg_lines=textwrap.wrap(msg, width=35 if big else 34)
    for k,line in enumerate(msg_lines[:3]):
        svg.append(f'<text x="115" y="{desc_y+k*53}" font-size="35" font-family="Arial, sans-serif" fill="#D8E7F2">{escape(line)}</text>')
    svg.extend([
       f'<rect x="90" y="{cta_y}" rx="28" width="{width-180}" height="95" fill="{accent}"/>',
       f'<text x="125" y="{cta_y+62}" font-size="39" font-family="Arial, sans-serif" font-weight="700" fill="{a}">CONTACT [BUSINESS NAME]</text>',
       f'<path d="M 80 {height-118} L {width-80} {height-118}" stroke="#8CACBD" stroke-width="2" opacity=".5"/>',
       f'<text x="85" y="{height-65}" font-size="31" font-family="Arial, sans-serif" fill="#E2F3F6">[WEBSITE / PHONE / SERVICE AREA]</text>',
       '</svg>'
    ])
    im=Image.new("RGB",(width,height),a)
    draw=ImageDraw.Draw(im)
    draw.rectangle((0,0,width,upper), fill=b)
    draw.ellipse((width-310,-140,width+130,300),fill="#173F52")
    draw.ellipse((-20,upper-165,240,upper+95),fill="#14364D")
    draw.line((70,upper-105,430,upper-105), fill=accent, width=12)
    draw.text((75,95),"LOCAL PLUMBING CONTENT TEMPLATE",font=font(36,True),fill=accent)
    draw.rectangle((75,title_y-66,89,title_y+title_size+55),fill=accent)
    for pos,line in enumerate(lines):
        draw.text((115,title_y-title_size+pos*title_size),line,font=font(title_size,True),fill="white")
    for k,line in enumerate(msg_lines[:3]):
        draw.text((115,desc_y-38+k*53),line,font=font(35),fill="#D8E7F2")
    draw.rounded_rectangle((90,cta_y,width-90,cta_y+95), radius=28, fill=accent)
    draw.text((125,cta_y+22),"CONTACT [BUSINESS NAME]",font=font(39,True),fill=a)
    draw.line((80,height-118,width-80,height-118),fill="#5F839D",width=2)
    draw.text((85,height-100),"[WEBSITE / PHONE / SERVICE AREA]",font=font(29),fill="#E2F3F6")
    return "\n".join(svg),im

def run(out:Path):
    out.mkdir(parents=True,exist_ok=True)
    (out/"editable_svg").mkdir(exist_ok=True)
    (out/"preview_png").mkdir(exist_ok=True)
    rows=[]
    for idx,spec in enumerate(PRODUCT,1):
        name=f"plumbing_post_{idx:02d}"
        for label,w,h in [("square",1080,1080),("story",1080,1920)]:
            svg,im=design(idx-1,spec,w,h)
            (out/"editable_svg"/f"{name}_{label}.svg").write_text(svg,encoding="utf-8")
            im.save(out/"preview_png"/f"{name}_{label}.png",optimize=True)
        rows.append({"post":name,"headline":f"{spec[0]} {spec[1]}","caption":spec[3],"suggested_cta":"Contact [Business Name] with details to discuss availability."})
    with (out/"captions.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)
    (out/"START_HERE.txt").write_text(
       "PLUMBING SOCIAL MEDIA CONTENT KIT | ORIGINAL DIGITAL DOWNLOAD\n\n"
       "Includes 12 editable SVG square posts, 12 editable SVG vertical stories, "
       "24 matching PNG previews, and 12 original copy captions in captions.csv.\n\n"
       "EDITING: Use free Inkscape or another SVG editor to replace [BUSINESS NAME], "
       "[WEBSITE / PHONE / SERVICE AREA] and every brand/service detail, then export PNG. "
       "These are NOT Canva templates. The included PNGs show placeholders and must be customized "
       "before publishing. Review plumbing claims and client-approved offers before posting.\n"
       "LICENSE: Single purchasing business may adapt/use final graphics for its own marketing. "
       "Do not redistribute, resell, repackage or transfer source files to third parties.\n"
       "No SEO rankings, sales, licensed status or customer results are promised.\n",encoding="utf-8")
    (out/"listing_draft.txt").write_text(
       "WORKING TITLE: Plumbing Social Media Kit | 12 Editable Posts + 12 Stories | "
       "Plumber Marketing Captions | SVG + PNG Digital Download\n"
       "PROPOSED TEST PRICE: $14.99 (not validated conversion-optimal)\n"
       "DELIVERY: 24 editable SVG templates (12 square + 12 stories), 24 PNG "
       "reference previews, 12 original captions CSV, plain-language start guide.\n"
       "REQUIRES: Free SVG editor such as Inkscape. Canva not included. "
       "PNG previews contain placeholders; customize before use.\n"
       "NO PHYSICAL ITEM. No guaranteed traffic, rankings, clients or revenue.\n"
       "AI disclosure: Designed with seller-directed AI assistance where applicable.\n"
       "SELLER MUST VERIFY Etsy policy/category/fees, platform account approval, gallery, and final publish.\n",encoding="utf-8")
    zip_path=out.parent/"PLUMBING_SOCIAL_KIT_READY_FOR_REVIEW.zip"
    with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file():z.write(p,p.relative_to(out))
    # Host-owned physical-file checks: no AI reviewer can overrule these.
    import xml.etree.ElementTree as ET
    from PIL import Image as PILImage
    svgs=list((out/"editable_svg").glob("*.svg"))
    pngs=list((out/"preview_png").glob("*.png"))
    assert len(svgs)==24 and len(pngs)==24, (len(svgs),len(pngs))
    for p in svgs: ET.parse(p)
    for p in pngs:
        with PILImage.open(p) as img:
            img.verify()
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None
        assert len(z.namelist())==51
    assert zip_path.stat().st_size < 20_000_000
    summary={"status":"LOCAL_QA_PASSED_AWAITING_HUMAN_VISUAL_AND_MARKETPLACE_REVIEW",
       "sku":"plumbing_social_kit_v1","editable_svg":len(svgs),
       "png_previews":len(pngs),"captions":len(rows),"zip_bytes":zip_path.stat().st_size,
       "zip_path":str(zip_path),"seller_ready":False,"published":False,"sold":False}
    (out.parent/"QA_REPORT.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    return summary

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",default="output/marketplace/plumbing_social_kit_v1")
    args=parser.parse_args()
    run(Path(args.out))
