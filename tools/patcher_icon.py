#!/usr/bin/env python3
"""Draw patcher/icon.ico (original art: star and "64").

Dev only; needs Pillow and DejaVu Sans Bold.
"""

import math

from PIL import Image, ImageDraw, ImageFont

N = 1024
img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# background rounded square with vertical gradient
bg = Image.new("RGBA", (N, N))
for y in range(N):
    t = y / (N - 1)
    c = (round(12 + (30 - 12) * t), round(24 + (64 - 24) * t), round(74 + (168 - 74) * t), 255)
    ImageDraw.Draw(bg).line([(0, y), (N, y)], fill=c)
mask = Image.new("L", (N, N), 0)
ImageDraw.Draw(mask).rounded_rectangle([24, 24, N - 24, N - 24], radius=200, fill=255)
img.paste(bg, (0, 0), mask)
d.rounded_rectangle([24, 24, N - 24, N - 24], radius=200, outline=(86, 117, 216, 255), width=22)
# star
cx, cy, R, r = N / 2, N * 0.43, N * 0.34, N * 0.145
pts = []
for i in range(10):
    a = -math.pi / 2 + i * math.pi / 5
    rad = R if i % 2 == 0 else r
    pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
d.polygon([(x + 14, y + 18) for x, y in pts], fill=(7, 15, 51, 255))
d.polygon(pts, fill=(255, 210, 63, 255))
font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 360)
txt = "64"
bb = d.textbbox((0, 0), txt, font=font)
tw = bb[2] - bb[0]
x = (N - tw) / 2 - bb[0]
y = N * 0.60 - bb[1]
d.text(
    (x, y), txt, font=font, fill=(255, 255, 255, 255), stroke_width=34, stroke_fill=(7, 15, 51, 255)
)

sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
img.save(
    str(__import__("pathlib").Path(__file__).resolve().parent.parent / "patcher" / "icon.ico"),
    sizes=sizes,
)
