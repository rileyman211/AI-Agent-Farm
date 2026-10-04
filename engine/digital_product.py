"""Read-only structural gate for the Corporate Lunch buyer ZIP. No Etsy access."""
import json
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
import xml.etree.ElementTree as ET

DESIGNS = ('catering_menu', 'office_lunch_flyer', 'order_sign',
           'social_post', 'social_story')
REQUIRED = {f'editable_sources/{n}.svg' for n in DESIGNS} | {
    f'pdf_samples/{n}.pdf' for n in DESIGNS} | {'buyer_instructions.txt', 'license.txt'}

def validate(path):
    errors = []
    try:
        size = Path(path).stat().st_size
        if size > 20_000_000:
            errors.append('Upload exceeds conservative 20MB limit')
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            if len(names) != len(set(names)):
                errors.append('Duplicate archive paths')
            if set(names) != REQUIRED:
                errors.append(f'Unexpected/missing files: {sorted(set(names) ^ REQUIRED)}')
            if sum(i.file_size for i in infos) > 100_000_000:
                errors.append('Expanded archive exceeds 100MB inspection budget')
            for i in infos:
                p = PurePosixPath(i.filename)
                if p.is_absolute() or '..' in p.parts or '\\' in i.filename:
                    errors.append(f'Unsafe path: {i.filename}')
                if i.flag_bits & 1:
                    errors.append('Encrypted archive member')
            if not errors:
                corrupt = z.testzip()
                if corrupt:
                    errors.append(f'CRC failure: {corrupt}')
                for name in sorted(REQUIRED):
                    data = z.read(name)
                    if not data:
                        errors.append(f'Empty file: {name}')
                    elif name.endswith('.pdf') and not data.startswith(b'%PDF-'):
                        errors.append(f'Invalid PDF signature: {name}')
                    elif name.endswith('.svg'):
                        if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
                            errors.append(f'Unsupported XML declarations: {name}')
                            continue
                        root = ET.fromstring(data)
                        if root.tag != '{http://www.w3.org/2000/svg}svg':
                            errors.append(f'Not an SVG root: {name}')
                        for el in root.iter():
                            if el.tag.rsplit('}', 1)[-1] in ('script', 'foreignObject'):
                                errors.append(f'Active SVG content: {name}')
                            for key, value in el.attrib.items():
                                if key.lower().rsplit('}', 1)[-1].startswith('on'):
                                    errors.append(f'SVG event handler: {name}')
                                if key.rsplit('}', 1)[-1] == 'href' and not value.startswith(('#', 'data:image/png;base64,', 'data:image/jpeg;base64,')):
                                    errors.append(f'External SVG reference: {name}')
                                if re.search(r'url\s*\(', value, re.I) and any(not target.strip(" \t\"'").startswith('#') for target in re.findall(r'url\s*\(([^)]*)\)', value, re.I)):
                                    errors.append(f'External/unsupported CSS URL: {name}')
                        if any(el.tag.rsplit('}', 1)[-1] == 'style' and re.search(r'url\s*\(|@import', el.text or '', re.I) for el in root.iter()):
                            errors.append(f'CSS URL requires manual inspection: {name}')
    except (OSError, zipfile.BadZipFile, RuntimeError, ET.ParseError) as exc:
        errors.append(str(exc))
    return {'structural_check_passed': not errors, 'errors': errors,
            'human_review_required': True, 'published': False}

if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python validate_upload.py BUYER_DOWNLOAD.zip')
    result = validate(sys.argv[1])
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['structural_check_passed'] else 1)