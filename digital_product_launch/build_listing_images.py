"""Render three offline listing images from the current Corporate Lunch buyer ZIP.

These are proposed listing assets, not a publication or channel acceptance check.
All design previews come from the exact PDF samples included in the buyer ZIP.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import zipfile

import fitz
from PIL import Image, ImageDraw, ImageFont, ImageOps

from build_buyer_download import build
from validate_upload import validate


ROOT = Path(__file__).resolve().parent
SIZE = (2000, 2000)
NAVY = '#0F172A'
BLUE = '#0284C7'
LIGHT = '#F1F5F9'
GRAY = '#475569'
WHITE = '#FFFFFF'


def font(size: int, bold: bool = False):
    for name in (('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'),
                 ('Arial Bold.ttf' if bold else 'Arial.ttf')):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def pdf_preview(archive: zipfile.ZipFile, name: str) -> Image.Image:
    with fitz.open(stream=archive.read(f'pdf_samples/{name}.pdf'), filetype='pdf') as doc:
        if len(doc) != 1:
            raise ValueError(f'{name}: expected one PDF sample page')
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(3, 3), alpha=False)
        return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)


def card(canvas: Image.Image, image: Image.Image, label: str,
         box: tuple[int, int, int, int]):
    x, y, w, h = box
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((x, y, x + w, y + h), radius=24, fill=WHITE)
    preview = ImageOps.contain(image, (w - 48, h - 130), Image.Resampling.LANCZOS)
    canvas.paste(preview, (x + (w - preview.width) // 2, y + 24))
    draw.text((x + 28, y + h - 88), label, font=font(31, True), fill=NAVY)


def render(archive: zipfile.ZipFile) -> dict[str, Image.Image]:
    names = {
        'catering_menu': 'Catering menu',
        'office_lunch_flyer': 'Office lunch flyer',
        'order_sign': 'Order sign',
        'social_post': 'Square social post',
        'social_story': 'Vertical social story',
    }
    previews = {name: pdf_preview(archive, name) for name in names}
    images = {}

    hero = Image.new('RGB', SIZE, LIGHT)
    draw = ImageDraw.Draw(hero)
    draw.rectangle((0, 0, 2000, 440), fill=NAVY)
    draw.text((88, 72), 'CORPORATE LUNCH', font=font(96, True), fill=WHITE)
    draw.text((88, 205), 'MARKETING KIT', font=font(96, True), fill=WHITE)
    draw.text((92, 342), '5 editable SVG templates  |  5 PDF samples',
              font=font(42), fill='#BAE6FD')
    for i, name in enumerate(('catering_menu', 'office_lunch_flyer', 'order_sign')):
        card(hero, previews[name], names[name], (65 + i * 635, 505, 600, 1130))
    draw.text((86, 1715), 'Editable sample designs. Replace all business details.',
              font=font(44, True), fill=NAVY)
    draw.text((86, 1790), 'Photos and a working ordering QR are not included.',
              font=font(39), fill=GRAY)
    images['01_kit_overview.jpg'] = hero

    contents = Image.new('RGB', SIZE, LIGHT)
    draw = ImageDraw.Draw(contents)
    draw.text((84, 60), 'FIVE MATCHING DESIGNS', font=font(83, True), fill=NAVY)
    draw.text((86, 176), 'Actual previews of the included PDF samples',
              font=font(42), fill=GRAY)
    for i, name in enumerate(names):
        row, col = divmod(i, 3)
        card(contents, previews[name], names[name],
             (65 + col * 635, 310 + row * 740, 600, 700))
    draw.text((86, 1850), 'Buyer ZIP: SVG sources, PDF samples, instructions and license.',
              font=font(35, True), fill=NAVY)
    images['02_included_designs.jpg'] = contents

    customize = Image.new('RGB', SIZE, LIGHT)
    draw = ImageDraw.Draw(customize)
    draw.rectangle((0, 0, 2000, 385), fill=NAVY)
    draw.text((84, 55), 'MAKE THE TEMPLATES YOURS',
              font=font(74, True), fill=WHITE)
    draw.text((88, 177), 'Editable SVG source files  |  PDF samples for reference',
              font=font(40), fill='#BAE6FD')
    draw.text((88, 272), 'SVG-capable editor required. Not Canva templates.',
              font=font(39, True), fill=WHITE)
    card(customize, previews['office_lunch_flyer'], 'Replace the photo placeholder',
         (85, 445, 875, 1150))
    card(customize, previews['order_sign'], 'Add your own tested QR',
         (1040, 445, 875, 1150))
    draw.text((86, 1705), 'Replace sample names, prices, menu terms and contact details.',
              font=font(38, True), fill=NAVY)
    draw.text((86, 1790), 'No food photography or live ordering QR is included.',
              font=font(38), fill=GRAY)
    images['03_customize_before_use.jpg'] = customize
    return images


def main() -> list[Path]:
    buyer_zip = build()
    if not validate(buyer_zip)['structural_check_passed']:
        raise ValueError('buyer ZIP failed structural validation')
    with zipfile.ZipFile(buyer_zip) as archive:
        images = render(archive)
    destination = ROOT / 'listing_images'
    destination.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.listing-images-', dir=ROOT) as temp:
        staged = Path(temp)
        for name, image in images.items():
            image.save(staged / name, format='JPEG', quality=90, optimize=True)
        for name in images:
            (staged / name).replace(destination / name)
    return [destination / name for name in images]


if __name__ == '__main__':
    for path in main():
        print(path)
