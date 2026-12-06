"""Rebuild the Earth GLB with a 4096x2048 albedo (the supplied file carries 8192x4096, 4.4 MB).

Usage: python scripts/optimize-earth-glb.py SOURCE.glb public/models/earth.glb
Geometry (8 737 vertices) and material are copied unchanged; only the embedded JPEG is resampled.
"""
import io, json, struct, sys
from PIL import Image

src, dst = sys.argv[1], sys.argv[2]
d = open(src, 'rb').read()
jl = struct.unpack('<I', d[12:16])[0]
j = json.loads(d[20:20 + jl])
bin0 = 20 + jl + 8
views = j['bufferViews']
img_view = j['images'][0]['bufferView']

def chunk(v):
    o = bin0 + v.get('byteOffset', 0)
    return d[o:o + v['byteLength']]

im = Image.open(io.BytesIO(chunk(views[img_view]))).convert('RGB').resize((4096, 2048), Image.LANCZOS)
buf = io.BytesIO(); im.save(buf, 'JPEG', quality=86, optimize=True, progressive=True)

out, new_views = b'', []
for i, v in enumerate(views):
    data = buf.getvalue() if i == img_view else chunk(v)
    pad = (-len(out)) % 4
    out += b'\0' * pad
    nv = dict(v); nv['byteOffset'] = len(out); nv['byteLength'] = len(data)
    new_views.append(nv); out += data
out += b'\0' * ((-len(out)) % 4)
j['bufferViews'] = new_views; j['buffers'][0]['byteLength'] = len(out)
js = json.dumps(j, separators=(',', ':')).encode(); js += b' ' * ((-len(js)) % 4)
total = 12 + 8 + len(js) + 8 + len(out)
with open(dst, 'wb') as f:
    f.write(b'glTF' + struct.pack('<II', 2, total))
    f.write(struct.pack('<I', len(js)) + b'JSON' + js)
    f.write(struct.pack('<I', len(out)) + b'BIN\0' + out)
print(dst, total, 'bytes')
