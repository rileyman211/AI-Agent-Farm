"""Validate user-staged media before recording or queueing a client order."""
import base64
import json
import tempfile
from pathlib import Path
from .photo_renderer import validate

def validate_media_inputs(inputs, business):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder); (root/'input').mkdir()
        names=set()
        for item in inputs:
            name=item.get('name')
            if not isinstance(name,str) or not name or Path(name).name!=name or '/' in name or '\\' in name or name in {'.','..'} or name in names:
                raise ValueError('Source filenames must be unique plain filenames')
            names.add(name)
            raw=base64.b64decode(item.get('content',''),validate=True) if item.get('encoding')=='base64' else str(item.get('content','')).encode()
            if len(raw)>5*1024*1024:raise ValueError('Each source file must be under 5 MB')
            (root/'input'/name).write_bytes(raw)
        brief=json.loads((root/'input/media_brief.json').read_text(encoding='utf-8'))
        if brief.get('business')!=business:raise ValueError('Media brief business must match client intake')
        validate(root,brief)