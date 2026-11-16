from pathlib import Path
from html import escape
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import reportlab
import fitz
from PIL import Image, ImageOps, ImageDraw
ROOT=Path(__file__).parent
FONT_ROOT=Path(reportlab.__file__).parent/'fonts'
pdfmetrics.registerFont(TTFont('BuyerVera',str(FONT_ROOT/'Vera.ttf')))
pdfmetrics.registerFont(TTFont('BuyerVeraBold',str(FONT_ROOT/'VeraBd.ttf')))
NAVY='#0F172A'; TEAL='#0284C7'; WHITE='#FFFFFF'; GRAY='#475569'; LIGHT='#E2E8F0'
class Design:
 def __init__(self,name,w,h):
  self.name=name;self.w=w;self.h=h;self.svg=[];self.c=canvas.Canvas(str(ROOT/(name+'.pdf')),pagesize=(w,h),invariant=1);self.rect(0,0,w,h,WHITE)
 def rect(self,x,y,w,h,color):
  self.c.setFillColor(HexColor(color));self.c.rect(x,self.h-y-h,w,h,fill=1,stroke=0);self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')
 def text(self,x,y,text,size=14,color=NAVY,bold=False):
  font='BuyerVeraBold' if bold else 'BuyerVera';self.c.setFont(font,size);self.c.setFillColor(HexColor(color));self.c.drawString(x,self.h-y,text)
  self.svg.append(f'<text x="{x}" y="{y}" font-family="Arial, Helvetica, sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}">{escape(text)}</text>')
 def finish(self):
  self.c.showPage();self.c.save();(ROOT/(self.name+'.svg')).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}pt" height="{self.h}pt" viewBox="0 0 {self.w} {self.h}">'+''.join(self.svg)+'</svg>')
  doc=fitz.open(ROOT/(self.name+'.pdf'));assert len(doc)==1;doc[0].get_pixmap(matrix=fitz.Matrix(1.1,1.1)).save(ROOT/(self.name+'.png'))
def header(d,eyebrow,title,sub):
 d.rect(0,0,d.w,225,NAVY);d.rect(36,40,36,5,TEAL);d.text(36,75,'YOUR RESTAURANT',13,WHITE,True);d.text(36,111,eyebrow,11,'#7DD3FC',True);d.text(36,159,title,36,WHITE,True);d.text(36,195,sub,13,LIGHT)
def footer(d):
 d.rect(36,d.h-95,d.w-72,3,TEAL);d.text(36,d.h-62,'yourwebsite.com  |  YOUR PHONE',13,NAVY,True);d.text(36,d.h-35,'EDITABLE SAMPLE - replace menu, prices and business details.',9,GRAY)
def make():
 d=Design('catering_menu',612,792);header(d,'OFFICE LUNCH / TEAM EVENTS','Feed the whole team.','A simple menu for meetings, milestones and busy workdays.')
 for y,title,desc,price in [(275,'INDIVIDUAL LUNCH BOXES','Main, side and a small treat.','$18 / person'),(385,'BUILD-YOUR-OWN BUFFET','Two mains, two sides and serving essentials.','$24 / person'),(495,'SHAREABLE PARTY TRAYS','A flexible spread for a hungry group.','$65 / tray')]:
  d.text(36,y,title,17,NAVY,True);d.text(36,y+29,desc,12,GRAY);d.text(36,y+57,price,20,TEAL,True);d.rect(36,y+76,540,1,LIGHT)
 d.text(36,625,'Minimum order: 10 people  |  Order 48 hours ahead',12,NAVY,True);d.text(36,651,'Sample terms. Confirm delivery, fees and dietary requests.',11,GRAY);footer(d);d.finish()
 d=Design('office_lunch_flyer',612,792);header(d,'CORPORATE LUNCH MADE SIMPLE','Lunch, handled.','Bring your team together over something worth sharing.')
 d.rect(36,255,540,195,LIGHT);d.text(139,357,'ADD YOUR FOOD PHOTO',17,GRAY,True)
 d.text(36,501,'A better break for your team.',25,NAVY,True)
 for y,t in [(543,'01   Pick your menu.'),(581,'02   Tell us your headcount.'),(619,'03   Confirm your pickup or delivery.')]:d.text(36,y,t,17,NAVY)
 d.text(36,661,'ASK ABOUT OFFICE LUNCH PACKAGES',13,TEAL,True);footer(d);d.finish()
 d=Design('order_sign',612,792);header(d,'TAKE THE NEXT STEP','Order your next lunch.','Explore our menu and contact us to arrange your order.')
 d.rect(176,280,260,260,LIGHT);d.text(218,391,'ADD YOUR QR',20,GRAY,True);d.text(209,423,'Replace with a tested',13,GRAY);d.text(218,446,'ordering QR code.',13,GRAY)
 d.text(93,594,'GOOD FOOD. EASY PLANNING.',23,NAVY,True);d.text(104,632,'Lunch boxes / Catering / Team celebrations',13,GRAY);footer(d);d.finish()
 d=Design('social_post',600,600);header(d,'OFFICE LUNCH / CATERING','Your team. Our table.','Make the next meeting a little more delicious.')
 d.rect(36,255,528,175,LIGHT);d.text(151,349,'ADD YOUR FOOD PHOTO',17,GRAY,True);d.text(36,474,'NOW TAKING TEAM ORDERS',21,TEAL,True);footer(d);d.finish()
 d=Design('social_story',450,800);header(d,'TEAM LUNCH / CATERING','Make lunch count.','An easy way to feed your next team gathering.')
 d.rect(36,255,378,245,LIGHT);d.text(107,381,'ADD FOOD PHOTO',17,GRAY,True);d.text(36,549,'A menu for every meeting.',25,NAVY,True);d.text(36,590,'Lunch boxes. Party trays. Shared spreads.',13,GRAY);d.text(36,645,'CONTACT US TO PLAN YOUR ORDER',14,TEAL,True);footer(d);d.finish()
 thumbnails=[]
 for n in ['catering_menu','office_lunch_flyer','order_sign','social_post','social_story']:
  im=Image.open(ROOT/(n+'.png')).convert('RGB');thumb=ImageOps.contain(im,(270,360));tile=Image.new('RGB',(300,405),'#F1F5F9');tile.paste(thumb,((300-thumb.width)//2,15));ImageDraw.Draw(tile).text((12,382),n.replace('_',' ').title(),fill=NAVY);thumbnails.append(tile)
 sheet=Image.new('RGB',(1500,405),'white')
 for i,t in enumerate(thumbnails):sheet.paste(t,(i*300,0))
 sheet.save(ROOT/'listing_preview.png')
if __name__=='__main__':make()
