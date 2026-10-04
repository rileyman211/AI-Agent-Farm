from pathlib import Path
import base64, io, json, subprocess
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderSVG
import fitz

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'digital_product_launch/editing_evidence'
OUT.mkdir(parents=True,exist_ok=True)
NS='http://www.w3.org/2000/svg'
ET.register_namespace('',NS)
image=Image.new('RGB',(1080,390),'#15803D')
draw=ImageDraw.Draw(image)
draw.rectangle((30,30,1050,360),fill='#F59E0B')
draw.text((50,50),'IMAGE REPLACEMENT TEST - NOT INCLUDED FOOD PHOTOGRAPHY',fill='#0F172A')
bio=io.BytesIO();image.save(bio,format='PNG'); photo=bio.getvalue()
qr=QrCodeWidget('https://example.com/ordering-export-test')
d=Drawing(300,300)
x0,y0,x1,y1=qr.getBounds()
d.add(qr)
d.scale(300/(x1-x0),300/(y1-y0))
qr_svg=OUT/'qr_test.svg'
qr_svg.write_text(renderSVG.drawToString(d))
subprocess.run(['inkscape',str(qr_svg),'--export-type=png','--export-filename='+str(OUT/'qr_test.png')],check=True,capture_output=True)
qr_data=(OUT/'qr_test.png').read_bytes()
results=[]
for design,data,coords in [('office_lunch_flyer',photo,(36,255,540,195)),('order_sign',qr_data,(176,280,260,260))]:
    tree=ET.parse(ROOT/'digital_product_sample'/f'{design}.svg');root=tree.getroot()
    x,y,w,h=coords
    for el in list(root):
        tag=el.tag.rsplit('}',1)[-1]
        if tag=='text':
            ey=float(el.get('y',0))
            if y<ey<y+h:root.remove(el)
            elif el.text and 'YOUR RESTAURANT' in el.text:el.text='EXPORT TEST RESTAURANT'
        elif tag=='rect' and el.get('x')==str(x) and el.get('y')==str(y): root.remove(el)
    ET.SubElement(root,f'{{{NS}}}image',{'x':str(x),'y':str(y),'width':str(w),'height':str(h),'{http://www.w3.org/1999/xlink}href':'data:image/png;base64,'+base64.b64encode(data).decode()})
    svg=OUT/f'{design}_replacement.svg';tree.write(svg,encoding='utf-8',xml_declaration=True)
    pdf=OUT/f'{design}_replacement.pdf'
    subprocess.run(['inkscape',str(svg),'--export-type=pdf','--export-filename='+str(pdf)],check=True,capture_output=True)
    doc=fitz.open(pdf); assert len(doc)==1 and 'EXPORT TEST RESTAURANT' in doc[0].get_text()
    assert doc[0].get_images(), 'embedded image missing'
    pix=doc[0].get_pixmap(matrix=fitz.Matrix(1.5,1.5));pix.save(str(OUT/f'{design}_replacement.png'))
    results.append({'design':design,'embedded_image_present_in_export':True,'pages':1,'method':'programmatic SVG replacement + Inkscape CLI PDF export','gui_editing_tested':False,'qr_scan_tested':False})
(OUT/'results.json').write_text(json.dumps(results,indent=2))
images=[Image.open(OUT/f'{n}_replacement.png') for n in ('office_lunch_flyer','order_sign')]
sheet=Image.new('RGB',(images[0].width*2,images[0].height),'#F8FAFC')
for i,im in enumerate(images): sheet.paste(im,(i*images[0].width,0))
sheet.save(ROOT/'replacement_review.png')
print(json.dumps(results,indent=2))