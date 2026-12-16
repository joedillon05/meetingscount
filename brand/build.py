"""Builds the ActionsCount+ brand files from one drawing of the mark.

Run from the repo root:  python brand/build.py
Needs Pillow, fonttools and brotli (pip install pillow fonttools brotli).
Writes brand/svg, brand/png and the app icons in static/icons.
"""
from io import BytesIO
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'brand'
FONT = ROOT / 'static/vendor/fonts/atkinson-hyperlegible-next-latin-wght-normal.woff2'

GREEN, MINT = '#0b6b50', '#5fd3a6'
INK, NIGHT, WHITE, MIST = '#0d1513', '#0c1110', '#ffffff', '#f3f5f4'

# The mark on a 32 unit grid: four strokes and a check that crosses them.
BARS = [9, 13.5, 18, 22.5]
CHECK = [(6.5, 16.5), (12, 22), (26, 8)]


def mark_svg(tile, ink, size=None):
    pts = ' '.join(f'{x},{y}' for x, y in CHECK)
    bars = ''.join(f'M{x} 9v14' for x in BARS)
    attrs = f' width="{size}" height="{size}"' if size else ''
    tile_el = f'<rect width="32" height="32" rx="8" fill="{tile}"/>' if tile else ''
    cut = tile or 'none'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"{attrs}>{tile_el}'
            f'<path d="{bars}" stroke="{ink}" stroke-width="2.6" stroke-linecap="round"/>'
            + (f'<polyline points="{pts}" fill="none" stroke="{cut}" stroke-width="6.5" stroke-linecap="round" stroke-linejoin="round"/>' if tile else '')
            + f'<polyline points="{pts}" fill="none" stroke="{ink}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def draw_mark(img, x0, y0, size, tile, ink, tile_on=True):
    """Draw the mark at (x0, y0), size pixels square, onto a Pillow image."""
    d = ImageDraw.Draw(img)
    u = size / 32

    def P(x, y):
        return (x0 + x * u, y0 + y * u)

    def stroke(points, width, color):
        w = width * u
        d.line([P(*p) for p in points], fill=color, width=round(w), joint='curve')
        for p in points:
            cx, cy = P(*p)
            d.ellipse([cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2], fill=color)

    if tile_on:
        d.rounded_rectangle([x0, y0, x0 + size - 1, y0 + size - 1], radius=8 * u, fill=tile)
    for x in BARS:
        stroke([(x, 9), (x, 23)], 2.6, ink)
    if tile_on:
        stroke(CHECK, 6.5, tile)
    stroke(CHECK, 2.6, ink)


def supersample(w, h, bg, fn, k=4):
    big = Image.new('RGBA', (w * k, h * k), bg)
    fn(big, k)
    return big.resize((w, h), Image.LANCZOS)


def font_ttf(weight):
    f = TTFont(str(FONT))
    f.flavor = None
    inst = instantiateVariableFont(f, {'wght': weight})
    buf = BytesIO()
    inst.save(buf)
    buf.seek(0)
    return inst, buf


def text_path(font, text, size, x, y):
    """SVG path data for text set in the instanced font, baseline at y."""
    gs, cmap = font.getGlyphSet(), font.getBestCmap()
    scale = size / font['head'].unitsPerEm
    hmtx, out, pen_x = font['hmtx'], [], x
    for ch in text:
        g = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, pen_x, y)))
        out.append(pen.getCommands())
        pen_x += hmtx[g][0] * scale
    return ' '.join(out), pen_x


def main():
    (OUT / 'svg').mkdir(parents=True, exist_ok=True)
    (OUT / 'png').mkdir(parents=True, exist_ok=True)
    icons = ROOT / 'static/icons'

    # SVG marks
    (OUT / 'svg/mark.svg').write_text(mark_svg(GREEN, WHITE))
    (OUT / 'svg/mark-on-dark.svg').write_text(mark_svg(MINT, NIGHT))
    (OUT / 'svg/mark-ink.svg').write_text(mark_svg(None, INK))
    (OUT / 'svg/mark-white.svg').write_text(mark_svg(None, WHITE))

    # SVG lockups, with the name drawn as outlines so they need no font
    font, buf = font_ttf(600)
    for name, ink, plus, tile, tile_ink in [('lockup', INK, GREEN, GREEN, WHITE),
                                            ('lockup-on-dark', '#e8efec', MINT, MINT, NIGHT)]:
        word, end = text_path(font, 'ActionsCount', 30, 46, 30)
        plus_d, end = text_path(font, '+', 30, end + 1, 30)
        inner = mark_svg(tile, tile_ink).split('>', 1)[1].rsplit('</svg>', 1)[0]
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {end + 2:.0f} 40">'
               f'<g transform="translate(0 4)">{inner}</g>'
               f'<path d="{word}" fill="{ink}"/><path d="{plus_d}" fill="{plus}"/></svg>')
        (OUT / f'svg/{name}.svg').write_text(svg)

    # PNG marks and app icons
    for size in (512, 1024):
        supersample(size, size, (0, 0, 0, 0), lambda im, k, s=size: draw_mark(im, 0, 0, s * k, GREEN, WHITE)) \
            .save(OUT / f'png/mark-{size}.png')
    supersample(1024, 1024, (0, 0, 0, 0), lambda im, k: draw_mark(im, 0, 0, 1024 * k, MINT, NIGHT)) \
        .save(OUT / 'png/mark-on-dark-1024.png')
    for name, size in [('icon-192.png', 192), ('icon-512.png', 512), ('apple-touch-icon.png', 180)]:
        # Full-bleed tile: the OS rounds the corners itself on a home screen.
        def fn(im, k, s=size):
            d = ImageDraw.Draw(im)
            d.rectangle([0, 0, s * k, s * k], fill=GREEN)
            pad = s * k * 0.1
            draw_mark(im, pad, pad, s * k - 2 * pad, GREEN, WHITE)
        supersample(size, size, GREEN, fn).convert('RGB').save(icons / name)

    def maskable(im, k, s=512):
        pad = s * k * 0.2          # stays inside the 80% safe zone
        draw_mark(im, pad, pad, s * k - 2 * pad, GREEN, WHITE)
    supersample(512, 512, GREEN, maskable).convert('RGB').save(icons / 'maskable-512.png')

    # PNG lockups
    for name, bg, ink, plus, tile, tile_ink in [('lockup', MIST, INK, GREEN, GREEN, WHITE),
                                                ('lockup-on-dark', NIGHT, '#e8efec', MINT, MINT, NIGHT)]:
        def fn(im, k):
            draw_mark(im, 48 * k, 48 * k, 96 * k, tile, tile_ink)
            f = ImageFont.truetype(BytesIO(buf.getvalue()), 84 * k)
            d = ImageDraw.Draw(im)
            d.text((172 * k, 96 * k), 'ActionsCount', font=f, fill=ink, anchor='lm')
            w = d.textlength('ActionsCount', font=f)
            d.text((172 * k + w + 3 * k, 96 * k), '+', font=f, fill=plus, anchor='lm')
        supersample(860, 192, bg, fn).convert('RGB').save(OUT / f'png/{name}.png')

    # Social preview image (1200 x 630)
    def og(im, k):
        d = ImageDraw.Draw(im)
        name = ImageFont.truetype(BytesIO(buf.getvalue()), 40 * k)
        _, buf5 = font_ttf(500)
        head = ImageFont.truetype(BytesIO(buf5.getvalue()), 60 * k)
        draw_mark(im, 72 * k, 72 * k, 64 * k, MINT, NIGHT)
        d.text((156 * k, 104 * k), 'ActionsCount+', font=name, fill=WHITE, anchor='lm')
        lines = ['One-tap meeting check-ins,', 'and a record officers', 'and courts can read']
        for i, line in enumerate(lines):
            d.text((72 * k, (300 + i * 76) * k), line, font=head, fill=WHITE, anchor='ls')
        # a large tally on the right, bleeding off the edge
        u = 13 * k
        x0, y0 = 760 * k, 150 * k
        for x in BARS:
            d.line([(x0 + x * u, y0 + 9 * u), (x0 + x * u, y0 + 23 * u)], fill=MINT, width=round(2.6 * u))
            for yy in (9, 23):
                cx, cy = x0 + x * u, y0 + yy * u
                r = 1.3 * u
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=MINT)
        pts = [(x0 + x * u, y0 + y * u) for x, y in CHECK]
        for w, c in ((6.5, GREEN), (2.6, WHITE)):
            d.line(pts, fill=c, width=round(w * u), joint='curve')
            for cx, cy in pts:
                r = w * u / 2
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c)
    supersample(1200, 630, GREEN, og, k=2).convert('RGB').save(OUT / 'png/og-image.png')
    print('brand files written')


if __name__ == '__main__':
    main()
