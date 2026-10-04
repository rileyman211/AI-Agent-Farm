from pathlib import Path
import zipfile,fitz
from PIL import Image,ImageDraw,ImageFont,ImageOps
ROOT=Path(__file__).parent;SRC=ROOT.parent/'product_kit';OUT=ROOT/'listing_images';OUT.mkdir(exist_ok=True)
font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf';bold='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
def text(draw,xy,s,size=50,color='#0F172A',heavy=False):draw.text(xy,s,font=ImageFont.truetype(bold if heavy else font,size),fill=color)
def base(title,sub):
 im=Image.new('RGB',(2400,2400),'#F1F5F9');d=ImageDraw.Draw(im);text(d,(150,130),title,86,heavy=True);text(d,(150,265),sub,40);return im,d
def preview(name,size):
 doc=fitz.open(SRC/(name+'.pdf'));pix=doc[0].get_pixmap(matrix=fitz.Matrix(3,3));im=Image.frombytes('RGB',[pix.width,pix.height],pix.samples);return ImageOps.contain(im,size)
im,d=base('CORPORATE LUNCH & CATERING','5 coordinated designs | Editable SVG sources + PDF samples')
for n,x,y in [('catering_menu',180,480),('office_lunch_flyer',950,480),('order_sign',180,1460),('social_post',950,1490),('social_story',1640,480)]:
 p=preview(n,(590,820));im.paste(p,(x,y))
text(d,(950,2200),'SVG editor required. Photos / live QR not included.',34);im.save(OUT/'01_product_overview.jpg',quality=95)
im,d=base('WHAT YOU RECEIVE','One matching kit for office lunch promotions')
for i,line in enumerate(['01  Catering menu - US Letter','02  Office lunch flyer - US Letter','03  Order / QR sign - US Letter','04  Square social post - 1:1','05  Vertical story - 9:16','5 SVG sources + 5 PDF samples','Instructions and business-use license']):text(d,(180,550+i*185),line,58,heavy=i<5)
text(d,(180,2110),'Digital download. No physical product.',48);im.save(OUT/'02_included_files.jpg',quality=95)
im,d=base('EDIT. BRAND. EXPORT.','Use an SVG-capable editor, such as Inkscape')
for i,(a,b) in enumerate([('1. Open the SVG','Text and shapes remain editable.'),('2. Add your business details','Replace sample prices, photos and contact details.'),('3. Export and check','Print PDFs or export PNGs for social media.')]):
 text(d,(180,560+i*420),a,72,heavy=True);text(d,(180,680+i*420),b,43)
text(d,(180,1950),'These are SVG templates, not Canva templates.',49,heavy=True);text(d,(180,2050),'Photos and a working QR code are not included.',43);text(d,(180,2150),'Sample pricing must be replaced before use.',43);im.save(OUT/'03_editing_requirements.jpg',quality=95)
with zipfile.ZipFile(ROOT/'BUYER_DOWNLOAD.zip','w',zipfile.ZIP_DEFLATED) as z:
 for f in SRC.iterdir():
  if f.suffix in ('.svg','.pdf'):z.write(f,('editable_sources/' if f.suffix=='.svg' else 'pdf_samples/')+f.name)
 for name in ['buyer_instructions.md','license.md']:z.write(SRC/name,name.replace('.md','.txt'))
assert (ROOT/'BUYER_DOWNLOAD.zip').stat().st_size<20_000_000