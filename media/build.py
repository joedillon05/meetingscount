"""Builds the ActionsCount+ media package from one drawing of the mark.

Run from the repo root:  python media/build.py
Needs Pillow, fonttools and brotli (pip install pillow fonttools brotli).

Writes media/logo, media/icons, media/social, media/marketing and
media/brand-guide, and the app icons in static/icons. The screenshots in
media/screenshots are made separately (see media/README.md).

Marketing and social copy lives in COPY below, so it can be changed in one
place once it has been approved.
"""
import re
from io import BytesIO
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'media'
FONTS = ROOT / 'static/vendor/fonts'
SANS = FONTS / 'atkinson-hyperlegible-next-latin-wght-normal.woff2'
MONO = FONTS / 'atkinson-hyperlegible-mono-latin-wght-normal.woff2'

# ---------- colour ----------
GREEN, GREEN_STRONG, GREEN_TINT = '#0b6b50', '#14a372', '#e2f2eb'
MINT, NIGHT, NIGHT_SURFACE = '#5fd3a6', '#0c1110', '#121a18'
INK, INK_2, MUTED = '#0d1513', '#3b4743', '#5c6964'
MIST, WHITE, LINE = '#f3f5f4', '#ffffff', '#dbe2df'
NIGHT_INK, NIGHT_MUTED = '#e8efec', '#84928d'
AMBER, RED = '#de9d16', '#df4430'

# ---------- copy (draft: Joe to approve before any of it is published) ----------
COPY = {
    'line': 'Verifiable attendance for court-ordered meetings',
    'sub': 'One tap to check in. A record officers and courts can read.',
    'how': [
        ('Check in with one tap', 'At the meeting, the participant taps check in. The phone\'s location is checked against the meeting\'s allowed distance and time window.'),
        ('Unclear ones go to a person', 'Anything the system can\'t settle goes to the officer\'s review queue. Nothing counts or fails until the officer decides.'),
        ('Everyone reads the same record', 'Participants see every reason and every decision. Officers see the caseload and weekly progress. Judges and clerks see where each participant stands.'),
    ],
    'officers': [
        'A caseload with each person\'s weekly progress',
        'A review queue for check-ins that need a decision',
        'Attendance reports ready to print or share',
        'A court page for judges and clerks',
    ],
    'participants': [
        'Meetings nearby, and one tap to check in',
        'This week\'s count, kept as a tally',
        'Every reason behind every result',
    ],
    'contact': 'Contact details to be added',
}

# ---------- the mark: four strokes and a check that crosses them, on a 32 grid ----------
BARS = [9, 13.5, 18, 22.5]
CHECK = [(6.5, 16.5), (12, 22), (26, 8)]


def mark_svg(tile, ink, size=None):
    pts = ' '.join(f'{x},{y}' for x, y in CHECK)
    bars = ''.join(f'M{x} 9v14' for x in BARS)
    attrs = f' width="{size}" height="{size}"' if size else ''
    tile_el = f'<rect width="32" height="32" rx="8" fill="{tile}"/>' if tile else ''
    cut = (f'<polyline points="{pts}" fill="none" stroke="{tile}" stroke-width="6.5" '
           f'stroke-linecap="round" stroke-linejoin="round"/>') if tile else ''
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"{attrs}>{tile_el}'
            f'<path d="{bars}" stroke="{ink}" stroke-width="2.6" stroke-linecap="round"/>{cut}'
            f'<polyline points="{pts}" fill="none" stroke="{ink}" stroke-width="2.6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def svg_inner(svg):
    return svg.split('>', 1)[1].rsplit('</svg>', 1)[0]


def draw_mark(img, x0, y0, size, tile, ink):
    """Draw the mark at (x0, y0), size pixels square. tile=None draws strokes only."""
    d = ImageDraw.Draw(img)
    u = size / 32

    def P(x, y):
        return (x0 + x * u, y0 + y * u)

    def stroke(points, width, color):
        w = width * u
        d.line([P(*p) for p in points], fill=color, width=max(1, round(w)), joint='curve')
        for p in points:
            cx, cy = P(*p)
            d.ellipse([cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2], fill=color)

    if tile:
        d.rounded_rectangle([x0, y0, x0 + size - 1, y0 + size - 1], radius=8 * u, fill=tile)
    for x in BARS:
        stroke([(x, 9), (x, 23)], 2.6, ink)
    if tile:
        stroke(CHECK, 6.5, tile)
    stroke(CHECK, 2.6, ink)


def draw_tally(img, x0, y0, u, bars, check, cut):
    """The big tally used on social images: strokes, then a check with a cut around it."""
    d = ImageDraw.Draw(img)

    def seg(points, w, color):
        pts = [(x0 + x * u, y0 + y * u) for x, y in points]
        d.line(pts, fill=color, width=round(w * u), joint='curve')
        for cx, cy in pts:
            r = w * u / 2
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)

    for x in BARS:
        seg([(x, 9), (x, 23)], 2.6, bars)
    seg(CHECK, 6.5, cut)
    seg(CHECK, 2.6, check)


def tally_at(img, cx, cy, width, bars, check, cut):
    """Place the tally by its visible box: centre point and width (it is 22.1 units wide, 17.6 tall)."""
    u = width / 22.1
    draw_tally(img, cx - 16.25 * u, cy - 15.5 * u, u, bars, check, cut)
    return u


# ---------- fonts ----------
_cache = {}


def ttf(path, weight):
    key = (path, weight)
    if key not in _cache:
        f = TTFont(str(path))
        f.flavor = None
        inst = instantiateVariableFont(f, {'wght': weight})
        buf = BytesIO()
        inst.save(buf)
        _cache[key] = (inst, buf.getvalue())
    return _cache[key]


def font(size, weight=400, mono=False):
    return ImageFont.truetype(BytesIO(ttf(MONO if mono else SANS, weight)[1]), round(size))


def text_path(text, size, x, y, weight=600):
    """SVG path data for text set in the brand face, baseline at y. Returns (d, end_x)."""
    f = ttf(SANS, weight)[0]
    gs, cmap, hmtx = f.getGlyphSet(), f.getBestCmap(), f['hmtx']
    scale = size / f['head'].unitsPerEm
    out, pen_x = [], x
    for ch in text:
        g = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, pen_x, y)))
        out.append(pen.getCommands())
        pen_x += hmtx[g][0] * scale
    return ' '.join(o for o in out if o), pen_x


def wrap(d, text, f, width):
    lines, line = [], ''
    for word in text.split():
        trial = f'{line} {word}'.strip()
        if d.textlength(trial, font=f) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def para(d, xy, text, f, width, fill, leading=1.4):
    x, y = xy
    for line in wrap(d, text, f, width):
        d.text((x, y), line, font=f, fill=fill)
        y += f.size * leading
    return y


def canvas(w, h, bg, fn, k=2):
    big = Image.new('RGBA', (w * k, h * k), bg)
    fn(big, k)
    return big.resize((w, h), Image.LANCZOS).convert('RGB')


def save(img, path):
    """Write a PNG, but leave a file alone when its pixels haven't changed, so rebuilds don't churn git."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old = Image.open(path)
            if old.size == img.size and old.mode == img.mode and old.tobytes() == img.tobytes():
                return
        except OSError:
            pass
    img.save(path, optimize=True)


def lockup_png(d_img, x, y, h, k, ink, plus, tile, tile_ink):
    """Mark and name side by side; h is the mark height."""
    draw_mark(d_img, x, y, h, tile, tile_ink)
    f = font(h * 0.86, 600)
    d = ImageDraw.Draw(d_img)
    tx = x + h * 1.28
    d.text((tx, y + h / 2), 'ActionsCount', font=f, fill=ink, anchor='lm')
    w = d.textlength('ActionsCount', font=f)
    d.text((tx + w + h * 0.03, y + h / 2), '+', font=f, fill=plus, anchor='lm')
    return tx + w + d.textlength('+', font=f)


# ---------- logo ----------
def build_logo():
    svg, png = OUT / 'logo/svg', OUT / 'logo/png'
    svg.mkdir(parents=True, exist_ok=True)
    marks = {'mark': (GREEN, WHITE), 'mark-on-dark': (MINT, NIGHT),
             'mark-ink': (None, INK), 'mark-white': (None, WHITE)}
    for name, (tile, ink) in marks.items():
        (svg / f'{name}.svg').write_text(mark_svg(tile, ink))
        for size in (256, 512, 1024):
            def fn(im, k, s=size, t=tile, i=ink):
                draw_mark(im, 0, 0, s * k, t, i)
            img = Image.new('RGBA', (size * 4, size * 4), (0, 0, 0, 0))
            fn(img, 4)
            save(img.resize((size, size), Image.LANCZOS), png / f'{name}-{size}.png')

    lockups = {'lockup': (INK, GREEN, GREEN, WHITE), 'lockup-on-dark': (NIGHT_INK, MINT, MINT, NIGHT),
               'lockup-ink': (INK, INK, INK, WHITE), 'lockup-white': (WHITE, WHITE, WHITE, INK)}
    for name, (ink, plus, tile, tile_ink) in lockups.items():
        word, end = text_path('ActionsCount', 30, 46, 30)
        plus_d, end = text_path('+', 30, end + 1, 30)
        body = (f'<g transform="translate(0 4)">{svg_inner(mark_svg(tile, tile_ink))}</g>'
                f'<path d="{word}" fill="{ink}"/><path d="{plus_d}" fill="{plus}"/>')
        (svg / f'{name}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {end + 2:.0f} 40">{body}</svg>')
        for scale in (1, 2):
            w, h = 860 * scale, 192 * scale

            def fn(im, k, s=scale, a=(ink, plus, tile, tile_ink)):
                lockup_png(im, 48 * s * k, 48 * s * k, 96 * s * k, k, *a)
            img = Image.new('RGBA', (w * 2, h * 2), (0, 0, 0, 0))
            fn(img, 2)
            save(img.resize((w, h), Image.LANCZOS), png / f'{name}{"@2x" if scale == 2 else ""}.png')

    # name alone, for places that already show the mark
    for name, ink, plus in [('wordmark', INK, GREEN), ('wordmark-on-dark', NIGHT_INK, MINT)]:
        word, end = text_path('ActionsCount', 30, 0, 30)
        plus_d, end = text_path('+', 30, end + 1, 30)
        (svg / f'{name}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {end + 1:.0f} 38">'
            f'<path d="{word}" fill="{ink}"/><path d="{plus_d}" fill="{plus}"/></svg>')

    # stacked lockup: mark above the name, for square spaces
    for name, bg, ink, plus, tile, tile_ink in [('lockup-stacked', MIST, INK, GREEN, GREEN, WHITE),
                                                ('lockup-stacked-on-dark', NIGHT, NIGHT_INK, MINT, MINT, NIGHT)]:
        def fn(im, k, a=(ink, plus, tile, tile_ink)):
            d = ImageDraw.Draw(im)
            draw_mark(im, 400 * k, 220 * k, 224 * k, a[2], a[3])
            f = font(88 * k, 600)
            w = d.textlength('ActionsCount+', font=f)
            x = (1024 * k - w) / 2
            d.text((x, 600 * k), 'ActionsCount', font=f, fill=a[0], anchor='ls')
            d.text((x + d.textlength('ActionsCount', font=f), 600 * k), '+', font=f, fill=a[1], anchor='ls')
        save(canvas(1024, 760, bg, fn), png / f'{name}.png')


# ---------- icons ----------
UI_ICONS = None


def ui_icons():
    src = (ROOT / 'static/app/lib.js').read_text()
    block = src[src.index('const PATHS = {'):src.index('};', src.index('const PATHS = {'))]
    return dict(re.findall(r"^\s+(\w+): '(.*)',?$", block, re.M))


def build_icons():
    app = OUT / 'icons/app'
    app.mkdir(parents=True, exist_ok=True)
    static_icons = ROOT / 'static/icons'

    def tile_icon(size, pad):
        def fn(im, k):
            draw_mark(im, size * k * pad, size * k * pad, size * k * (1 - 2 * pad), GREEN, WHITE)
        return canvas(size, size, GREEN, fn, k=4)

    for name, size, pad in [('icon-192.png', 192, .1), ('icon-512.png', 512, .1),
                            ('apple-touch-icon.png', 180, .1), ('maskable-512.png', 512, .2)]:
        img = tile_icon(size, pad)
        save(img, static_icons / name)
        save(img, app / name)
    save(tile_icon(1024, .1), app / 'app-store-1024.png')
    (app / 'favicon.svg').write_text((static_icons / 'favicon.svg').read_text())
    for size in (16, 32, 48):
        img = Image.new('RGBA', (size * 8, size * 8), (0, 0, 0, 0))
        draw_mark(img, 0, 0, size * 8, GREEN, WHITE)
        save(img.resize((size, size), Image.LANCZOS), app / f'favicon-{size}.png')
    ico = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    draw_mark(ico, 0, 0, 256, GREEN, WHITE)
    ico.save(app / 'favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])

    ui = OUT / 'icons/ui'
    ui.mkdir(parents=True, exist_ok=True)
    icons = ui_icons()
    for name, paths in icons.items():
        (ui / f'{name}.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" fill="none" '
            f'stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>\n')
    cells = ''.join(
        f'<figure><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" '
        f'stroke-linecap="round" stroke-linejoin="round">{p}</svg><figcaption>{n}</figcaption></figure>'
        for n, p in icons.items())
    (ui / 'index.html').write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>ActionsCount+ interface icons</title><style>'
        'body{margin:0;padding:32px;font:15px/1.5 system-ui,sans-serif;background:#f3f5f4;color:#0d1513}'
        'h1{font-size:22px;font-weight:600;margin:0 0 4px}p{color:#5c6964;margin:0 0 24px}'
        '.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:8px}'
        'figure{margin:0;background:#fff;border:1px solid #dbe2df;border-radius:12px;padding:20px 8px 12px;display:grid;justify-items:center;gap:12px}'
        'svg{width:28px;height:28px}figcaption{font:13px ui-monospace,monospace;color:#3b4743}'
        f'</style></head><body><h1>Interface icons</h1><p>{len(icons)} line icons, 24 by 24, 1.9 stroke, coloured by the text around them. '
        'Each one is a file in this folder.</p>'
        f'<div class="g">{cells}</div></body></html>\n')
    return len(icons)


# ---------- social ----------
def social_card(w, h, k, im, headline, sub, layout):
    """Evergreen card: small lockup, headline, a line under it, and a big tally."""
    d = ImageDraw.Draw(im)
    s = min(w, h) / 630
    m = 72 * s
    draw_mark(im, m * k, m * k, 60 * s * k, MINT, NIGHT)
    d.text(((m + 80 * s) * k, (m + 30 * s) * k), 'ActionsCount+', font=font(38 * s * k, 600), fill=WHITE, anchor='lm')
    if layout == 'wide':
        hf = font(58 * s * k, 500)
        y = para(d, (m * k, 220 * s * k), headline, hf, (w * .56) * k, WHITE, 1.2)
        para(d, (m * k, y + 24 * s * k), sub, font(28 * s * k, 400), (w * .5) * k, '#bfe9d6', 1.4)
        tw = min(h * .56, w * .28)
        tally_at(im, (w - m - tw / 2) * k, (h * .52) * k, tw * k, MINT, WHITE, GREEN)
    elif layout == 'square':
        tw = w * .3
        tally_at(im, (w - m - tw / 2) * k, (h * .335) * k, tw * k, MINT, WHITE, GREEN)
        y = para(d, (m * k, h * .47 * k), headline, font(48 * s * k, 500), (w - 2 * m) * k, WHITE, 1.16)
        para(d, (m * k, y + 20 * s * k), sub, font(24 * s * k, 400), (w - 2 * m) * k, '#bfe9d6', 1.4)
    else:
        tw = w * .56
        tally_at(im, (w / 2) * k, (h * .3) * k, tw * k, MINT, WHITE, GREEN)
        y = para(d, (m * k, h * .52 * k), headline, font(62 * s * k, 500), (w - 2 * m) * k, WHITE, 1.16)
        para(d, (m * k, y + 28 * s * k), sub, font(30 * s * k, 400), (w - 2 * m) * k, '#bfe9d6', 1.4)


def build_social():
    out = OUT / 'social'
    posts = {
        'posts/linkedin-1200x627.png': (1200, 627, 'wide'),
        'posts/x-1600x900.png': (1600, 900, 'wide'),
        'posts/instagram-1080x1080.png': (1080, 1080, 'square'),
        'posts/instagram-story-1080x1920.png': (1080, 1920, 'tall'),
        'link-preview/og-image-1200x630.png': (1200, 630, 'wide'),
    }
    for path, (w, h, layout) in posts.items():
        img = canvas(w, h, GREEN, lambda im, k, w=w, h=h, l=layout: social_card(w, h, k, im, COPY['line'], COPY['sub'], l))
        save(img, out / path)

    for name, tile, ink, bg in [('profile/avatar-800.png', GREEN, WHITE, GREEN),
                                ('profile/avatar-800-on-dark.png', MINT, NIGHT, MINT),
                                ('profile/avatar-800-light.png', GREEN, WHITE, MIST)]:
        def fn(im, k, t=tile, i=ink, b=bg):
            if b == MIST:
                draw_mark(im, 160 * k, 160 * k, 480 * k, t, i)
            else:
                draw_mark(im, 120 * k, 120 * k, 560 * k, t, i)
        save(canvas(800, 800, bg, fn, k=2), out / name)

    for name, (w, h) in {'banners/linkedin-banner-1584x396.png': (1584, 396),
                         'banners/x-header-1500x500.png': (1500, 500)}.items():
        def fn(im, k, w=w, h=h):
            d = ImageDraw.Draw(im)
            # Profile photos cover the lower left on both sites, so the words sit right.
            f = font(h * .1 * k, 500)
            para(d, ((w * .3) * k, (h * .37) * k), COPY['line'], f, (w * .4) * k, WHITE, 1.2)
            tw = h * .56
            tally_at(im, (w - h * .2 - tw / 2) * k, (h * .5) * k, tw * k, '#2a9a74', '#7fe0b9', GREEN)
        save(canvas(w, h, GREEN, fn), out / name)


# ---------- marketing ----------
def one_pager():
    W, H = 1275, 1650   # US letter at 150 dpi

    def fn(im, k):
        d = ImageDraw.Draw(im)
        m = 84 * k
        d.rectangle([0, 0, W * k, 520 * k], fill=GREEN)
        draw_mark(im, m, m, 64 * k, MINT, NIGHT)
        d.text((m + 84 * k, m + 32 * k), 'ActionsCount+', font=font(36 * k, 600), fill=WHITE, anchor='lm')
        y = para(d, (m, 236 * k), COPY['line'], font(60 * k, 600), 860 * k, WHITE, 1.15)
        para(d, (m, y + 16 * k), COPY['sub'], font(28 * k, 400), 860 * k, '#bfe9d6')
        tally_at(im, (W - 84 - 110) * k, 250 * k, 220 * k, MINT, WHITE, GREEN)

        y = 600 * k
        d.text((m, y), 'How it works', font=font(30 * k, 600), fill=INK)
        y += 64 * k
        colw = (W * k - 2 * m - 2 * 40 * k) / 3
        for i, (title, body) in enumerate(COPY['how']):
            x = m + i * (colw + 40 * k)
            d.rounded_rectangle([x, y, x + 44 * k, y + 44 * k], radius=10 * k, fill=GREEN_TINT)
            d.text((x + 22 * k, y + 22 * k), str(i + 1), font=font(22 * k, 600, mono=True), fill=GREEN, anchor='mm')
            ty = para(d, (x, y + 64 * k), title, font(24 * k, 600), colw, INK, 1.25)
            para(d, (x, ty + 8 * k), body, font(19 * k, 400), colw, INK_2, 1.45)

        y = 1060 * k
        d.line([m, y, W * k - m, y], fill=LINE, width=2 * k)
        y += 40 * k
        half = (W * k - 2 * m - 48 * k) / 2
        for col, (title, items) in enumerate([('For officers and courts', COPY['officers']),
                                              ('For participants', COPY['participants'])]):
            x = m + col * (half + 48 * k)
            d.text((x, y), title, font=font(26 * k, 600), fill=INK)
            iy = y + 56 * k
            for item in items:
                d.rounded_rectangle([x, iy + 8 * k, x + 6 * k, iy + 30 * k], radius=3 * k, fill=GREEN_STRONG)
                iy = para(d, (x + 24 * k, iy), item, font(20 * k, 400), half - 24 * k, INK_2, 1.4) + 10 * k

        d.rounded_rectangle([m, 1470 * k, W * k - m, 1566 * k], radius=14 * k, fill=MIST, outline=LINE, width=2 * k)
        d.text((m + 32 * k, 1518 * k), COPY['contact'], font=font(22 * k, 500), fill=MUTED, anchor='lm')
    return canvas(W, H, WHITE, fn)


def build_marketing():
    out = OUT / 'marketing'
    page = one_pager()
    save(page, out / 'one-pager.png')
    page.save(out / 'one-pager.pdf', resolution=150)

    def header(im, k, w=1200, h=400):
        d = ImageDraw.Draw(im)
        lockup_png(im, 72 * k, 160 * k, 80 * k, k, WHITE, MINT, MINT, NIGHT)
    save(canvas(1200, 400, GREEN, header), out / 'email-header-1200x400.png')

    def slide(im, k, w=1920, h=1080):
        d = ImageDraw.Draw(im)
        lockup_png(im, 120 * k, 120 * k, 72 * k, k, WHITE, MINT, MINT, NIGHT)
        y = para(d, (120 * k, 440 * k), COPY['line'], font(96 * k, 600), 1100 * k, WHITE, 1.12)
        para(d, (120 * k, y + 32 * k), COPY['sub'], font(40 * k, 400), 1100 * k, '#bfe9d6')
        tally_at(im, (w - 120 - 240) * k, 560 * k, 480 * k, MINT, WHITE, GREEN)
    save(canvas(1920, 1080, GREEN, slide), out / 'slide-cover-1920x1080.png')

    def slide_light(im, k):
        d = ImageDraw.Draw(im)
        lockup_png(im, 120 * k, 120 * k, 72 * k, k, INK, GREEN, GREEN, WHITE)
        d.text((120 * k, 520 * k), 'Section title', font=font(80 * k, 600), fill=INK, anchor='ls')
        d.text((120 * k, 600 * k), 'A line that says what this section shows', font=font(36 * k, 400), fill=MUTED, anchor='ls')
        d.rectangle([0, 1040 * k, 1920 * k, 1080 * k], fill=GREEN)
    save(canvas(1920, 1080, MIST, slide_light), out / 'slide-section-1920x1080.png')


# ---------- brand guide ----------
def build_guide():
    W, H = 1650, 1275   # US letter landscape at 150 dpi
    pages = []

    def page(fn, bg=WHITE):
        pages.append(canvas(W, H, bg, fn))

    def title(d, k, t, sub):
        d.text((96 * k, 120 * k), t, font=font(52 * k, 600), fill=INK, anchor='ls')
        d.text((96 * k, 168 * k), sub, font=font(22 * k, 400), fill=MUTED, anchor='ls')

    def cover(im, k):
        d = ImageDraw.Draw(im)
        lockup_png(im, 96 * k, 96 * k, 72 * k, k, WHITE, MINT, MINT, NIGHT)
        d.text((96 * k, 720 * k), 'Brand guide', font=font(120 * k, 600), fill=WHITE, anchor='ls')
        para(d, (96 * k, 780 * k), 'A hand-kept tally. Four strokes, and a fifth that crosses them, drawn as a check, '
             'because a meeting only counts once it is verified.', font(30 * k, 400), 900 * k, '#bfe9d6')
        tally_at(im, 1310 * k, 470 * k, 440 * k, MINT, WHITE, GREEN)
    page(cover, GREEN)

    def logo(im, k):
        d = ImageDraw.Draw(im)
        title(d, k, 'Logo', 'The mark is the tally in an evergreen tile. Use the files in the logo folder; never redraw it.')
        boxes = [(MIST, GREEN, WHITE, 'Mark'), (NIGHT, MINT, NIGHT, 'On dark'),
                 (MIST, None, INK, 'One colour, ink'), (INK, None, WHITE, 'One colour, white')]
        for i, (bg, tile, ink, label) in enumerate(boxes):
            x = (96 + i * 372) * k
            d.rounded_rectangle([x, 230 * k, x + 340 * k, 570 * k], radius=20 * k, fill=bg, outline=LINE, width=2 * k)
            draw_mark(im, x + 90 * k, 310 * k, 160 * k, tile, ink)
            d.text((x, 604 * k), label, font=font(20 * k, 500), fill=INK_2, anchor='ls')
        # clear space
        x0, y0, s = 96 * k, 700 * k, 200 * k
        q = s / 4
        d.rectangle([x0, y0, x0 + s + 2 * q, y0 + s + 2 * q], outline=GREEN_STRONG, width=2 * k)
        draw_mark(im, x0 + q, y0 + q, s, GREEN, WHITE)
        para(d, (x0 + s + 2 * q + 40 * k, y0 + 10 * k), 'Clear space. Keep a quarter of the mark\'s width empty on every side. '
             'The smallest size is 16 pixels; below 24 pixels use the favicon files.', font(22 * k, 400), 420 * k, INK_2)
        d.text((960 * k, 720 * k), 'Don\'t', font=font(26 * k, 600), fill=INK)
        y = 768 * k
        for line in ['Recolour the tile or the strokes', 'Rotate, stretch or outline the mark',
                     'Set the name in another typeface', 'Put the green mark on a busy photo',
                     'Add a shadow, glow or gradient']:
            d.rounded_rectangle([960 * k, y + 10 * k, 966 * k, y + 32 * k], radius=3 * k, fill=RED)
            d.text((986 * k, y), line, font=font(22 * k, 400), fill=INK_2)
            y += 46 * k
    page(logo)

    def colour(im, k):
        d = ImageDraw.Draw(im)
        title(d, k, 'Colour', 'Evergreen is the only accent. It means "this counts". Amber and red only mark review and refusal.')
        sw = [('Evergreen', GREEN, 'Main button, counted, links, focus', WHITE),
              ('Tally green', GREEN_STRONG, 'Tally strokes and charts', WHITE),
              ('Mint', MINT, 'Evergreen on dark backgrounds', NIGHT),
              ('Ink', INK, 'Text', WHITE),
              ('Mist', MIST, 'Page background', INK),
              ('Night', NIGHT, 'Dark background', WHITE),
              ('Review', AMBER, 'In review, waiting on an officer', INK),
              ('Refused', RED, 'Not counted', WHITE)]
        for i, (name, hexv, role, tc) in enumerate(sw):
            col, row = i % 4, i // 4
            x, y = (96 + col * 372) * k, (240 + row * 470) * k
            d.rounded_rectangle([x, y, x + 340 * k, y + 280 * k], radius=20 * k, fill=hexv, outline=LINE, width=2 * k)
            d.text((x + 24 * k, y + 236 * k), hexv, font=font(24 * k, 400, mono=True), fill=tc, anchor='ls')
            d.text((x, y + 320 * k), name, font=font(26 * k, 600), fill=INK, anchor='ls')
            para(d, (x, y + 340 * k), role, font(20 * k, 400), 330 * k, MUTED)
    page(colour)

    def type_(im, k):
        d = ImageDraw.Draw(im)
        title(d, k, 'Type', 'Atkinson Hyperlegible, from the Braille Institute, so letters that look alike stay apart.')
        d.text((96 * k, 330 * k), 'Atkinson Hyperlegible Next', font=font(60 * k, 600), fill=INK, anchor='ls')
        rows = [(600, 'Semibold 600. Headings and the name'), (500, 'Medium 500. Labels and buttons'),
                (400, 'Regular 400. Everything you read')]
        y = 420 * k
        for wgt, line in rows:
            d.text((96 * k, y), line, font=font(34 * k, wgt), fill=INK_2, anchor='ls')
            y += 64 * k
        d.text((96 * k, 720 * k), 'Il1 O0 rn m', font=font(96 * k, 500), fill=GREEN, anchor='ls')
        d.text((96 * k, 770 * k), 'Letters other faces blur together', font=font(22 * k, 400), fill=MUTED, anchor='ls')
        d.text((96 * k, 930 * k), 'Atkinson Hyperlegible Mono', font=font(44 * k, 500, mono=True), fill=INK, anchor='ls')
        d.text((96 * k, 1000 * k), '9:54 AM   3 of 3   Code 482 913', font=font(34 * k, 400, mono=True), fill=INK_2, anchor='ls')
        d.text((96 * k, 1050 * k), 'Times, counts, codes and case numbers', font=font(22 * k, 400), fill=MUTED, anchor='ls')
        d.text((1100 * k, 330 * k), 'Sizes in the app', font=font(26 * k, 600), fill=INK, anchor='ls')
        y = 400 * k
        for size, label in [(64, 'Weekly count'), (30, 'Page title'), (22, 'Card title'), (16, 'Body'), (13, 'Small print')]:
            d.text((1100 * k, y), f'{size}', font=font(26 * k, 400, mono=True), fill=MUTED, anchor='ls')
            d.text((1180 * k, y), label, font=font(min(size, 40) * k, 500 if size > 16 else 400), fill=INK, anchor='ls')
            y += (min(size, 40) + 40) * k
    page(type_)

    def tally(im, k):
        d = ImageDraw.Draw(im)
        title(d, k, 'The tally in the app', 'The same strokes run from the logo to the weekly count on a participant\'s Today screen.')
        states = [('Counted', GREEN_STRONG, None), ('Counted', GREEN_STRONG, None), ('In review', AMBER, 'hatch'),
                  ('To go', None, None)]
        # Same proportions as .dots in participant.css (10 x 52 strokes, 14 apart), drawn four times larger.
        sw, sh, gap = 40 * k, 208 * k, 56 * k
        x0, y0 = 200 * k, 330 * k
        for i, (label, fill, kind) in enumerate(states):
            x = x0 + i * (sw + gap)
            box = [x, y0, x + sw, y0 + sh]
            if fill and not kind:
                d.rounded_rectangle(box, radius=sw / 2, fill=fill)
            elif kind:
                hatch = Image.new('RGB', im.size, '#fcf1d9')
                hd = ImageDraw.Draw(hatch)
                for yy in range(int(y0 - sw), int(y0 + sh + sw), int(18 * k)):
                    hd.line([x, yy + sw, x + sw, yy], fill=AMBER, width=int(6 * k))
                mask = Image.new('L', im.size, 0)
                ImageDraw.Draw(mask).rounded_rectangle(box, radius=sw / 2, fill=255)
                im.paste(hatch, (0, 0), mask)
                d.rounded_rectangle(box, radius=sw / 2, outline=AMBER, width=int(6 * k))
            else:
                d.rounded_rectangle(box, radius=sw / 2, fill='#e9eeec')
            d.text((x + sw / 2, y0 + sh + 48 * k), label, font=font(18 * k, 500), fill=MUTED, anchor='mm')
        # The fifth meeting: a stroke laid across the first four, tilted 24 degrees, with a ring of page colour.
        import math
        cx, cy = x0 + 1.5 * (sw + gap) + sw / 2, y0 + sh / 2
        half = 2.2 * (sw + gap)
        dx, dy = half * math.cos(math.radians(24)), half * math.sin(math.radians(24))
        for wdt, col in [(sw + 24 * k, WHITE), (sw, GREEN_STRONG)]:
            a, b = (cx - dx, cy + dy), (cx + dx, cy - dy)
            d.line([a, b], fill=col, width=int(wdt))
            for px, py in (a, b):
                d.ellipse([px - wdt / 2, py - wdt / 2, px + wdt / 2, py + wdt / 2], fill=col)
        d.text((cx + dx + 40 * k, cy - dy), 'Fifth meeting', font=font(18 * k, 500), fill=MUTED, anchor='lm')
        para(d, (840 * k, 330 * k), 'Each stroke is one meeting the order asks for. A counted meeting is solid '
             'tally green, one in review is hatched amber, one still to go is an empty groove. Every fifth meeting '
             'crosses the four before it, the way a tally always has.', font(26 * k, 400), 700 * k, INK_2, 1.5)
        para(d, (840 * k, 640 * k), 'Status is never colour alone. Every state also has an icon and a word.',
             font(26 * k, 500), 700 * k, INK, 1.5)
    page(tally)

    out = OUT / 'brand-guide'
    out.mkdir(parents=True, exist_ok=True)
    pages[0].save(out / 'brand-guide.pdf', save_all=True, append_images=pages[1:], resolution=150)
    for i, p in enumerate(pages, 1):
        save(p, out / f'pages/brand-guide-{i}.png')


def main():
    build_logo()
    n = build_icons()
    build_social()
    build_marketing()
    build_guide()
    print(f'media package written ({n} interface icons)')


if __name__ == '__main__':
    main()
