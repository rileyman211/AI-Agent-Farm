from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
ROOT=Path(__file__).parent
NAVY='#0F172A';TEAL='#0284C7';GRAY='#475569'
def text(c,x,y,s,size=12,color=NAVY,bold=False):
 c.setFillColor(HexColor(color));c.setFont('Helvetica-Bold' if bold else 'Helvetica',size);c.drawString(x,y,s)
def box(c,x,y,w,h,color):c.setFillColor(HexColor(color));c.rect(x,y,w,h,fill=1,stroke=0)
def para(c,s,y,w=520,x=46,size=11,color=GRAY):
 p=Paragraph(s,ParagraphStyle('body',fontName='Helvetica',fontSize=size,leading=size*1.45,textColor=HexColor(color)));_,h=p.wrap(w,600);p.drawOn(c,x,y-h);return y-h

def page(name,title,kicker):
 c=canvas.Canvas(str(ROOT/name),pagesize=(612,792));box(c,0,0,612,792,'#F8FAFC');box(c,0,620,612,172,NAVY)
 text(c,46,753,'PRICE MARKETING / FICTIONAL CLIENT BENCHMARK',10,'#7DD3FC',True)
 text(c,46,712,title,28,'#FFFFFF',True);text(c,46,674,kicker,12,'#E2E8F0')
 text(c,46,34,'FICTIONAL SAMPLE - All client details and scenarios are invented.',8,GRAY)
 return c
c=page('Asset_A_Service_and_Scenario.pdf','A clearer path to lunch orders.','ASSET A / OFFER, SCOPE AND ILLUSTRATIVE ECONOMICS')
text(c,46,582,'Lunch Studio | Proposed lead-generation scope',15,NAVY,True)
y=para(c,'A fictional office-lunch restaurant wants customers to understand its lunch-box offer and request a team order. Proposed scope: one landing-page draft, lunch flyer, order sign, inquiry CTA and a simple measurement plan. Confirm final scope in writing.',554)
box(c,46,345,520,125,'#E0F2FE');text(c,64,443,'Lead Generation Pro | $950 reference price',17,NAVY,True)
para(c,'Illustrative assumption: 12 additional team orders per month at $120 each = $1,440 in additional revenue. At an assumed 50% contribution margin, that is $720 before the project fee and other fixed costs.',422,w=484,x=64)
text(c,46,314,'90-day scenario: $2,160 contribution - $950 = $1,210',15,NAVY,True)
y=para(c,'This is arithmetic using invented assumptions, not a forecast. About 16 additional $120 orders at 50% contribution would cover the $950 fee. Actual demand, labor, food costs, capacity and acquisition costs may change the outcome.',287)
text(c,46,204,'Measure the path, then improve it.',17,NAVY,True)
para(c,'Track inquiries, accepted orders, average order value and variable costs. Compare against a documented baseline. Approve all menu prices, photos, links and operational terms before launch.',176)
text(c,46,89,'Free marketing audit: pricemarketing727@gmail.com',11,TEAL,True);c.save()
c=page('Asset_B_Lunch_Media_Concept.pdf','Lunch, handled.','ASSET B / TYPOGRAPHIC PROMOTION CONCEPT')
text(c,46,574,'LUNCH STUDIO',13,TEAL,True);text(c,46,534,'Feed the meeting.',36,NAVY,True);text(c,46,490,'Keep the planning simple.',24,NAVY)
box(c,46,309,520,139,NAVY)
text(c,66,412,'TEAM LUNCH BOX',12,'#7DD3FC',True);text(c,66,368,'$12 / person',35,'#FFFFFF',True)
text(c,66,332,'Main + side + small treat | Sample offer',12,'#E2E8F0')
for y,n,h,b in [(270,'01','Choose your headcount.','Sample minimum: 10 people.'),(205,'02','Choose pickup or delivery.','Availability and fees must be confirmed.'),(140,'03','Plan ahead.','Sample notice: 48 hours before your event.')]:
 text(c,46,y,n,18,TEAL,True);text(c,90,y,h,15,NAVY,True);text(c,90,y-22,b,11,GRAY)
text(c,46,70,'DEMO ONLY / No live ordering link or QR is connected.',10,TEAL,True);c.save()
c=page('Asset_C_Personalized_Pitch.pdf','Make the offer easy to act on.','ASSET C / OWNER CONVERSATION AND NEXT STEP')
text(c,46,580,'For the owner of fictional Lunch Studio',16,NAVY,True)
y=para(c,'Your sample team-lunch offer has a clear use: feeding a meeting without complicated planning. The proposed marketing concept puts the headcount, starting price and inquiry step in one place.',552)
text(c,46,470,'A focused first project',19,NAVY,True)
y=para(c,'Start with the $950 Lead Generation Pro reference scope: a landing-page draft and matching promotional materials. The final agreement should state the exact deliverables, revision limit, timeline and access needed. This sample is not a signed offer.',440)
text(c,46,343,'Before we build',19,NAVY,True)
y=para(c,'Confirm which items you want to promote, your real capacity, current menu prices, pickup/delivery rules and approved photos. Then review how inquiries will reach you and who will respond.',313)
text(c,46,221,'The next conversation',19,NAVY,True)
y=para(c,'Would a free marketing audit help you decide whether this scope fits? We can review the customer path, identify a concrete gap and agree on what success would be measured against.',191)
text(c,46,100,'Riley Price | Price Marketing',14,NAVY,True);text(c,46,76,'727-337-8964 | pricemarketing727@gmail.com',11,TEAL);c.save()
c=page('Audit_and_Launch_Review.pdf','An audit with clear evidence.','FICTIONAL CLIENT / BENCHMARK REVIEW')
sections=[('1. What is supplied','Fictional inputs: a $12 lunch box, 10-person minimum and 48-hour notice. These are invented production inputs. No live website, Maps listing, reviews or owner identity was researched.'),('2. What remains unknown','Actual menu, costs, photos, business contact, ordering destination, response time and capacity. No missing information should be presented as an observed business weakness.'),('3. Proposed customer path','Promotion -> landing page -> customer sees sample offer and terms -> inquiry to the restaurant. The included HTML is a local visual draft with no working order form or purchase flow.'),('4. Before publishing','Replace fictional inputs. Use approved authentic photos. Connect the correct inquiry or order destination. Test mobile layout, links, form receipt and QR destination. Confirm prices and terms with the owner.'),('5. Results to record','Document baseline inquiries and orders, then record actual inquiries, conversions, order value and variable costs. Keep unavailable values blank. A visual benchmark does not prove revenue improvement.')]
y=580
for h,b in sections:text(c,46,y,h,15,NAVY,True);y=para(c,b,y-17)-27
c.save()
print('4 benchmark PDFs created')