# ActionsCount+ media package

Everything you need to show ActionsCount+ outside the app, in one place. Every image here is drawn by `build.py` from the same mark and colours the app uses, so nothing drifts.

To rebuild after a change: `pip install pillow fonttools brotli`, then `python media/build.py` from the repo root.

## Folders

| Folder | What's in it | Use it for |
|---|---|---|
| `logo/svg` | Mark, lockup (mark and name) and wordmark, each in colour, on dark, ink and white. Text is outlined, so no font is needed | Anything printed or scaled: signs, letterhead, documents, the website |
| `logo/png` | The same as images. Marks at 256, 512 and 1024. Lockups at 860 wide and @2x. A stacked lockup for square spaces | Slides, email, Word and Google Docs |
| `icons/app` | Favicon (SVG, ICO, 16, 32, 48), home screen icons (192, 512, maskable), Apple touch icon, a 1024 app store icon | Websites, app stores, browser tabs |
| `icons/ui` | The 30 line icons the app uses, one SVG each, plus `index.html` to see them all | Mockups and docs that should match the app |
| `social/profile` | 800 by 800 profile images: evergreen, mint and light | LinkedIn, X, Instagram and Facebook profile photos |
| `social/banners` | LinkedIn banner 1584 by 396, X header 1500 by 500. The words sit right so the profile photo doesn't cover them | Page headers |
| `social/posts` | LinkedIn 1200 by 627, X 1600 by 900, Instagram 1080 by 1080, Instagram story 1080 by 1920 | Announcement posts |
| `social/link-preview` | 1200 by 630 image for when a link is shared | The site's `og:image` |
| `marketing` | One-pager for courts and counties (PNG and PDF, US letter), email header 1200 by 400, slide cover and section slide at 1920 by 1080 | Outreach to courts, county programs and partners |
| `screenshots` | The key app screens as self-contained HTML, a device frame and a script that turns them into PNGs | Decks, the website, the one-pager |
| `brand-guide` | A five-page PDF (logo, colour, type, the tally) with each page as a PNG, and the written guide in `README.md` | Handing the brand to anyone who designs for it |

## Copy to approve before it goes out

The words on the social images, banners, slides and one-pager are a draft. They describe only what the app does today and make no claims about customers, numbers or results. Change them in the `COPY` block at the top of `build.py` and rebuild.

- Headline: "Verifiable attendance for court-ordered meetings"
- Line under it: "One tap to check in. A record officers and courts can read."
- One-pager "How it works", "For officers and courts" and "For participants" lists
- One-pager contact box says "Contact details to be added"; add a real email, phone or site before printing

## Screenshots

The PNGs aren't in the repo yet, because they need a real browser to render. On a computer with Node:

```
cd media/screenshots
npm i -D playwright && npx playwright install chromium
node capture.mjs
```

That writes `png/plain` (the screen alone, at 2x) and `png/framed` (in a phone or desktop frame). The screens use the demo data from `app/seed.py`, not real people. Open any file in `screenshots/html` to see a screen without running anything.

## Fonts

Atkinson Hyperlegible Next and Atkinson Hyperlegible Mono, by the Braille Institute, under the SIL Open Font License. The files and licences are in `static/vendor/fonts`.
