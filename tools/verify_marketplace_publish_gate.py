#!/usr/bin/env python3
"""Independent physical-file and truth-condition check; never approves publication by itself."""
from __future__ import annotations
import argparse
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from PIL import Image

def run(mission_dir:Path,base_dir:Path):
    issues=[]
    output=mission_dir/"workspace"/"output"
    fiverr=output/"first_fiverr_gig.md"
    etsy=output/"first_etsy_listing.md"
    for item in (fiverr,etsy):
        if not item.is_file() or item.stat().st_size<900:
            issues.append("missing or thin physical draft: "+str(item))
    ft=fiverr.read_text(encoding="utf-8",errors="replace") if fiverr.exists() else ""
    et=etsy.read_text(encoding="utf-8",errors="replace") if etsy.exists() else ""
    if ft and not all(x in ft for x in ("$45","$95","$165")):
        issues.append("Fiverr tiers do not match published approved price ladder")
    if ft and not re.search(r'\b3\s+(?:social\s+)?captions\b',ft,re.I):
        issues.append("Fiverr $45 starter lacks required 3 social captions scope")
    if ft and not re.search(r'\bGoogle\s+Business\b',ft,re.I):
        issues.append("Fiverr $45 starter lacks 1 Google Business post scope")
    if ft and re.search(r'(?:request|get|solicit)\s+(?:a\s+)?5.star\s+reviews?|5.star prompts?',ft,re.I):
        issues.append("Fiverr copy improperly prompts for 5-star-only reviews")
    if ft and ('https://github.com/rileyman211/AI-Agent-Farm' in ft):
        issues.append("private repo referenced as public portfolio")
    if et and not all(x in et for x in ("1080","SVG","PNG","12")):
        issues.append("Etsy listing omits actual SVG/PNG counts and verified image dimensions")
    if et and re.search(r'600\s*[x×]\s*(?:600|1200)',et,re.I):
        issues.append("Etsy listing invents image dimensions 600px; real assets are 1080px")
    if et and re.search(r'(?:editable\s+in\s+Canva|(?<!not )Canva\s+templates|Canva\s+link\s+included)',et,re.I):
        issues.append("Etsy falsely promises Canva-editable files")
    if (ft+et) and re.search(r'(?:guaranteed\s+(?:sales|ranking|leads)|(?:already\s+)?(?:sold|published)\s+(?:today|on\s+Etsy))',ft+et,re.I):
        issues.append("unsupported sales/results/publication claim")
    bundle=base_dir/"output"/"marketplace"/"PLUMBING_SOCIAL_KIT_READY_FOR_REVIEW.zip"
    if not bundle.is_file():issues.append("actual product ZIP missing")
    else:
        with zipfile.ZipFile(bundle) as z:
            names=z.namelist()
            n_svg=[n for n in names if n.endswith(".svg")]
            n_png=[n for n in names if n.endswith(".png")]
            if len(n_svg)!=24 or len(n_png)!=24 or z.testzip() is not None:
                issues.append("ZIP count/CRC check failed")
            else:
                for n in n_svg: ET.fromstring(z.read(n))
                for n in n_png[:2]:
                    from io import BytesIO
                    with Image.open(BytesIO(z.read(n))) as im:
                        if im.width!=1080 or im.height not in (1080,1920):
                            issues.append("PNG dimensions differ from listing")
    status={
      "approval_status":"BLOCKED_REVISE" if issues else "HOST_PHYSICAL_CHECK_PASS_STILL_NEEDS_HUMAN_REVIEW",
      "issues":issues,"fiverr_file":str(fiverr),"etsy_file":str(etsy),
      "product_zip":str(bundle),"published":False,"paid":False
    }
    report=base_dir/"output"/"marketplace"/"QA_PUBLICATION_GATE.json"
    report.parent.mkdir(parents=True,exist_ok=True)
    report.write_text(json.dumps(status,indent=2),encoding="utf-8")
    print(json.dumps(status,indent=2))
    return 1 if issues else 0

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--mission",required=True)
    p.add_argument("--root",default=".")
    a=p.parse_args()
    raise SystemExit(run(Path(a.mission),Path(a.root)))
