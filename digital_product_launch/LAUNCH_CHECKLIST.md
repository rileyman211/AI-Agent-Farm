# Corporate Lunch Kit — first listing launch

Status: offline preparation only. Shop signup, identity verification, billing,
publication and marketplace integration are not confirmed complete.

## Seller setup
Use English, United States and USD if those accurately describe your shop.
Proposed name: PriceMarketingCo; availability is unverified.
Use pricemarketing727@gmail.com for the business account if you choose.
Complete credentials, legal/tax details, bank verification, ID/selfie and 2FA
directly on Etsy. Review the actual setup fee before paying. No fee is authorized
by this checklist. Choose individual/business status based on your real legal
setup, not simply your brand name.

## First listing draft
- Product: Corporate Lunch & Catering Marketing Kit.
- Price hypothesis: $19; demand and price are unvalidated.
- Type: digital, instant download.
- Upload BUYER_DOWNLOAD.zip, not this launch pack or the seller listing package.
- Upload the three listing images from listing_images.
- Use LISTING_COPY.txt as the starting copy. Keep the AI-assistance disclosure.
- State prominently: editable SVGs, PDF samples, NOT Canva templates.
- Explain that Inkscape text-edit/PDF-export checks were completed previously;
  this does not promise compatibility with every editor.
- Photos and working QR codes are not included. Buyer replaces placeholders,
  sample prices, business details and terms. No customization service included.
- Verify font availability and replace one photo and QR before publication;
  previous text-edit tests alone do not prove these workflows.
- Read the included license and ensure it matches the rights you intend to sell.
- Review the draft yourself before publishing or paying listing/setup fees.

## Offline check
Run: python validate_upload.py path/to/BUYER_DOWNLOAD.zip
This checks archive integrity, required files, PDF signatures, SVG parsing and
external SVG dependencies. It cannot confirm visual quality, font rendering,
buyer usability, ownership rights or an Etsy upload.

## After the listing goes live
Record the listing URL, publication date, price and actual fees. Start without
paid ads; do not bulk-generate variants yet. Review at 7 and 14 days after launch.
Log Etsy visits, orders, revenue, refunds and editing/support problems manually.
Conversion = orders / visits (undefined when visits are zero). Record questions
verbatim without buyer personal information. Fix repeat usability problems before
expanding. With little traffic, demand remains unknown; no sales does not by
itself prove the product is bad. No invented visits, sales or reviews.

## Next farm integration
Use this validator as a local packaging gate, followed by a human review gate.
Later add a read-only performance import after the shop and authorized access
exist. Publishing, account access and paid advertising remain separate approvals.
The validator is wired into the digital_product_pilot host QA gate in this build. It verifies archive contents against the reviewed output files.

## Official references (checked 2026-10-03)
- https://help.etsy.com/hc/en-us/articles/115015672808-How-to-Open-an-Etsy-Shop
- https://help.etsy.com/hc/en-us/articles/115015628347-How-to-Manage-Your-Digital-Listings
- https://help.etsy.com/hc/en-us/articles/115014483627-What-are-the-Fees-and-Taxes-for-Selling-on-Etsy
- https://help.etsy.com/hc/en-us/articles/115015628847-What-are-Payment-Processing-Fees-for-Selling-on-Etsy

Etsy permits up to five attached digital files, maximum 20MB each. This kit uses
one ZIP. Illustrative US $19 sale proceeds: $16.745 before rounding, advertising,
taxes, setup costs, refunds and production/support time, assuming a $0.20 listing
fee, 6.5% transaction fee and 3% + $0.25 payment processing. Not net profit.