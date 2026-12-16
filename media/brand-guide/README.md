# ActionsCount+ brand guide

## The idea

A tally kept by hand. Four strokes, and a fifth that crosses them. In ActionsCount+ every meeting is one stroke, and the fifth stroke is a check, because a meeting only counts once it is verified. The mark is that tally in an evergreen tile. The same tally is the participant's weekly count in the app.

## Files

The logo files are in `../logo`, the app icons in `../icons/app` and a five-page version of this guide in `brand-guide.pdf`. See `../README.md` for the whole package.

| File | Use |
|---|---|
| `logo/svg/mark.svg` | The mark on light backgrounds, and the default everywhere |
| `logo/svg/mark-on-dark.svg` | The mark on dark backgrounds |
| `logo/svg/mark-ink.svg`, `logo/svg/mark-white.svg` | One-colour marks for print, stamps and embossing |
| `logo/svg/lockup*.svg`, `logo/svg/wordmark*.svg` | Mark and name together, or the name alone, with the name as outlines |

To change the mark, edit the drawing at the top of `media/build.py` and run `python media/build.py` from the repo root. That redraws every file in the package and the icons in `static/icons`.

## Colour

| Role | Light | Dark |
|---|---|---|
| Evergreen, what counts: primary action, counted meeting, links, focus | `#0b6b50` | `#5fd3a6` |
| Evergreen, strong fill: tally strokes, counted on charts | `#14a372` | `#2fb886` |
| Background | `#f3f5f4` | `#0c1110` |
| Surface | `#ffffff` | `#121a18` |
| Ink | `#0d1513` | `#e8efec` |
| Secondary text | `#3b4743` | `#a9b7b2` |
| Muted text | `#5c6964` | `#84928d` |
| In review (amber) | `#855300` text, `#de9d16` fill | `#f2c46b`, `#d9a031` |
| Not counted (red) | `#b42318` text, `#df4430` fill | `#ff9a8c`, `#e65a46` |

Evergreen is the only accent. Amber and red mark review and refusal and nothing else. White text on `#0b6b50` passes WCAG AA for body text.

## Type

- **Atkinson Hyperlegible Next**, by the Braille Institute, for everything. Letters that are easy to mix up, like I, l and 1 or O and 0, are drawn to stay apart. Weights 400, 500 and 600.
- **Atkinson Hyperlegible Mono** for times, counts, codes and case numbers.

Both are under the SIL Open Font License and ship with the app in `static/vendor/fonts`.

## Using the mark

- Keep clear space around the mark of at least a quarter of its width.
- Don't recolour the tile, rotate it, or set the name in another typeface.
- The smallest size for the mark is 16 pixels. Below 24 pixels, use the favicon files in `icons/app`.
