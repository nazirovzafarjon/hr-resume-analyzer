# YolLab brand mark

The name comes from the Uzbek *yollab*, "hiring", which is what the product
helps teams do. In English it reads as "Yol Lab"; to an Uzbek ear *yol* also
recalls *yo'l*, the road, as in a career path.

The logo is the **folded page**: a resume page whose top-right corner is
folded over, with a capital Y cut out of it. It joins the product's initial
with the thing it works on, the resume. The Y sits inside a page on purpose:
a bare white Y on an orange tile would look like Y Combinator's and Hacker
News' icons, above all as a 16 px favicon.

| File | Use |
| --- | --- |
| `logo-mark.svg`, `logo-mark-512.png` | The mark on its own, in brand colours, on light or dark backgrounds |
| `logo-lockup.svg`, `logo-lockup.png` | Mark + "YolLab" on light backgrounds |
| `logo-lockup-dark.svg`, `logo-lockup-dark.png` | The same on dark backgrounds |
| `logo-app-icon.svg`, `logo-app-icon-512.png` | White mark on an orange rounded tile: avatars, app stores, favicons |
| `logo-mark-black.svg`, `logo-mark-white.svg` | One-colour versions (print, engraving, photos); the fold is cut out by a thin gap |
| `telegram-bot-avatar.png` | 640 × 640 profile photo for the Telegram bot (see below) |
| `telegram-description.png` | 640 × 360 description picture, shown in an empty chat with the bot (see below) |

All text in these files is converted to outlines, so they render the same
everywhere without the font installed.

## Colours

| Role | Hex |
| --- | --- |
| Page (the Y is cut out, so the background shows through) | `#f97316` (`--color-primary`) |
| Fold on the plain mark | `#c2410c` (`--color-primary-active`) |
| Fold on the orange tile | `#fed7aa` (`--color-primary-border`) |
| Lockup text "Yol" | `#18181b` on light, `#fafaf9` on dark |
| Lockup text "Lab" | `#f97316` (`--color-primary`) on both |

The admin console recolours the in-app mark (ink page, orange fold) so an
administrator can tell the workspaces apart; that variant lives only in the CRM.

## Type

The lockup sets "YolLab" in Manrope ExtraBold (800), tracking −0.02 em:
"Yol" in the text colour, "Lab" in the brand orange, so both readings of
the name show. The apps keep the system font for the name next to the mark
but use the same two colours (`BrandName.tsx` in the CRM, `Logo.tsx` on the
landing, the email header).

## Usage

- Keep clear space around the mark of at least the width of the fold.
- Smallest size: 16 px tall for the mark, 24 px for the app icon.
- Do not recolour the plain mark, add effects, rotate it, or stretch it.
- On photos or busy backgrounds use the app icon or a one-colour version.

## Where the mark appears

- **CRM** (`crm/src/components/brand/BrandMark.tsx`, inline SVG): the sidebar,
  the top bar on phones and tablets (where the sidebar is a drawer), the auth
  pages, the candidate portal, the Telegram Mini App sign-in screen and the
  crash screen. `crm/index.html` shows the same mark as a boot splash while
  the bundle loads.
- **Landing** (`landing/src/components/ui/BrandMark.tsx`): header, footer and
  the hero's dashboard mockup.
- **Browser and home screen**: `favicon.svg`, `apple-touch-icon.png`,
  `icon-192.png`, `icon-512.png` and `manifest.webmanifest` in `crm/public/`
  and `landing/public/`; the landing's `og-image.png` is its link preview.
- **Emails** (`backend/app/services/email.py`): a header with
  `crm/public/email-logo.png`, loaded from `FRONTEND_BASE_URL`, next to the
  name as text, so the header still reads when a client blocks images.
- **Exports** (`backend/app/services/export_service.py`): PDF and Word reports
  start with `backend/app/assets/brand/logo-lockup.png`; PDF, Word and Excel
  table headers use the brand orange.

### Telegram bot profile

The bot sets its own name, About (short description), Description and
command menu on every start, in Uzbek, Russian and English, with Uzbek as
the default for other languages. The texts live in
`backend/app/bot/profile.py`, so a new bot token needs nothing more from
BotFather for them.

The two pictures can only be uploaded in [@BotFather](https://t.me/BotFather)
(`/mybots` → the bot → Edit Bot):

- **Edit Botpic:** `docs/brand/telegram-bot-avatar.png`. Telegram crops it to a
  circle; the page stays inside it.
- **Edit Description Picture:** `docs/brand/telegram-description.png`
  (exactly 640 × 360, as BotFather requires).

Leave **Edit Privacy Policy** until the landing's `/privacy` page holds the
real policy, then give BotFather that page's address.

The same image (or `og-image.png`) can be uploaded as the GitHub repository's
social preview under Settings → General.

## Regenerating the files

Every image listed above is rendered by
[`scripts/brand/render-brand-assets.mjs`](../../scripts/brand/render-brand-assets.mjs),
which holds the mark geometry. If the mark changes, update the path data there,
in both `BrandMark.tsx` files and in the boot splash in `crm/index.html`, then
run (no Node needed on the host):

```sh
MSYS_NO_PATHCONV=1 docker run --rm -v "$PWD:/repo" node:24-alpine sh -c '
  mkdir /tools && cd /tools && npm init -y >/dev/null &&
  npm i --no-audit --no-fund opentype.js@1.3.4 @resvg/resvg-js@2.6.2 @fontsource/manrope@5.3.0 @fontsource/inter@5.3.0 &&
  cp /repo/scripts/brand/render-brand-assets.mjs . && node render-brand-assets.mjs /repo'
```

(`MSYS_NO_PATHCONV=1` is only needed in Git Bash on Windows.)
