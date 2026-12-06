"""Bake local web textures. Usage: python3 scripts/prepare-orbit-textures.py SOURCE_DIR.
NASA source URLs and credits are in src/assets/orbit/README.md. Requires Pillow.
"""
from pathlib import Path
import math
import random
import sys
from PIL import Image, ImageDraw, ImageFilter, ImageChops

source = Path(sys.argv[1])
out = Path(__file__).resolve().parents[1] / 'src/assets/orbit'
out.mkdir(parents=True, exist_ok=True)

def save(im, name, quality=93):
    im.save(out / name, 'WEBP', quality=quality, method=6)

land = Image.open(source / 'earth.tif').convert('RGBA')
base = Image.new('RGBA', land.size, (8, 27, 48, 255))
base.alpha_composite(land)
for width in (8192, 4096):
    save(base.convert('RGB').resize((width, width // 2), Image.Resampling.LANCZOS), f'earth-color-{width}.webp')
mask = land.getchannel('A').resize((4096, 2048), Image.Resampling.LANCZOS)
roughness = mask.point(lambda v: round(42 + v * .76))
height = Image.open(source / 'height.jpg').convert('L').resize((4096, 2048), Image.Resampling.LANCZOS)
save(Image.merge('RGB', (height, roughness, mask)), 'earth-surface-4096.webp', 98)
# CPC frames encode cloud optical thickness in alpha, not premultiplied RGB.
cloud = Image.open(source / 'clouds.tif').getchannel('A')
save(cloud, 'earth-clouds-4096.webp', 96)

# Deterministic, tileable folded MLI blanket: multiscale creases, not painted lighting.
rng = random.Random(1847)
s = 4096
foil = Image.new('L', (s, s), 128)
for spacing, strength in [(1024, 55), (256, 32), (64, 13)]:
    layer = Image.new('L', (s, s), 128)
    d = ImageDraw.Draw(layer)
    for _ in range((s // spacing) ** 2 * 3):
        x, y = rng.randrange(s), rng.randrange(s)
        length = rng.randrange(spacing // 2, spacing * 2)
        angle = rng.random() * math.tau
        dx, dy = math.cos(angle) * length, math.sin(angle) * length
        for ox in (-s, 0, s):
            for oy in (-s, 0, s):
                d.line((x+ox, y+oy, x+ox+dx, y+oy+dy), fill=128+strength, width=max(2, spacing//45))
                d.line((x+ox+4, y+oy+4, x+ox+dx+4, y+oy+dy+4), fill=128-strength, width=max(2, spacing//50))
    layer = layer.filter(ImageFilter.GaussianBlur(max(1, spacing / 180)))
    foil = ImageChops.add(foil, layer, scale=1, offset=-128)
wear = foil.point(lambda v: max(50, min(150, int(82 + (v-128)*.55))))
foil_surface = Image.merge('RGB', (foil, wear, Image.new('L', foil.size, 255)))
for width in (4096, 2048):
    save(foil_surface.resize((width, width), Image.Resampling.LANCZOS), f'satellite-foil-surface-{width}.webp', 96)

# 4K PV array. The same UV atlas is shared by all six modules.
pv = Image.new('RGB', (4096,4096), '#92999c')
d = ImageDraw.Draw(pv)
for row in range(12):
    for col in range(8):
        x, y = 32 + col*504, 32 + row*336
        w, h, cut = 490, 322, 24
        k = rng.randrange(7)
        d.polygon([(x+cut,y),(x+w-cut,y),(x+w,y+cut),(x+w,y+h-cut),(x+w-cut,y+h),(x+cut,y+h),(x,y+h-cut),(x,y+cut)],fill=(10+k,20+k,39+k*2))
        for yy in range(y+10,y+h-8,9):
            d.line((x+8,yy,x+w-8,yy),fill=(42,55,74),width=1)
        for xx in (x+w//3,x+2*w//3):
            d.line((xx,y+4,xx,y+h-4),fill=(154,159,167),width=3)
        d.rectangle((x+w//2-10,y-5,x+w//2+10,y+6),fill='#d4bf86')
for width in (4096, 2048):
    save(pv.resize((width, width), Image.Resampling.LANCZOS), f'satellite-cells-{width}.webp', 96)
print('\n'.join(f'{p.name}: {p.stat().st_size/1024:.0f} KiB' for p in out.glob('*.webp')))
