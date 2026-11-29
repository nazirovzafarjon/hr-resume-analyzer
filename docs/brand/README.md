# Resume Analyzer brand mark

The logo is the **folded R**: a capital R whose top-right corner is folded like
the corner of a page. It joins the product's initial with the thing it works
on, the resume.

| File | Use |
| --- | --- |
| `logo-mark.svg`, `logo-mark-512.png` | The mark on its own, in brand colours, on light or dark backgrounds |
| `logo-lockup.svg`, `logo-lockup.png` | Mark + "Resume Analyzer" on light backgrounds |
| `logo-lockup-dark.svg`, `logo-lockup-dark.png` | The same on dark backgrounds |
| `logo-app-icon.svg`, `logo-app-icon-512.png` | White mark on an orange rounded tile: avatars, app stores, favicons |
| `logo-mark-black.svg`, `logo-mark-white.svg` | One-colour versions (print, engraving, photos); the fold is cut out by a thin gap |

All text in these files is converted to outlines, so they render the same
everywhere without the font installed.

## Colours

| Role | Hex |
| --- | --- |
| Letter | `#f97316` (`--color-primary`) |
| Fold on the plain mark | `#c2410c` (`--color-primary-active`) |
| Fold on the orange tile | `#fed7aa` (`--color-primary-border`) |
| Lockup text | `#18181b` on light, `#fafaf9` on dark |

The admin console recolours the in-app mark (ink letter, orange fold) so an
administrator can tell the workspaces apart; that variant lives only in the CRM.

## Type

The lockup sets "Resume" in Manrope ExtraBold (800) and "Analyzer" in Manrope
Medium (500), tracking −0.02 em. The apps themselves keep the system font for
the name next to the mark.

## Usage

- Keep clear space around the mark of at least the width of the fold.
- Smallest size: 16 px tall for the mark, 24 px for the app icon.
- Do not recolour the plain mark, add effects, rotate it, or stretch it.
- On photos or busy backgrounds use the app icon or a one-colour version.

## Where the mark lives in code

- `crm/src/components/brand/BrandMark.tsx` and
  `landing/src/components/ui/BrandMark.tsx`: inline SVG used in the sidebar,
  auth pages, candidate portal, landing header/footer and the hero mockup.
- `crm/public/` and `landing/public/`: `favicon.svg`, `apple-touch-icon.png`;
  the landing also has `icon-192.png`, `icon-512.png` (manifest) and
  `og-image.png` (social previews).

## Regenerating the files

Every file listed above is rendered by
[`scripts/brand/render-brand-assets.mjs`](../../scripts/brand/render-brand-assets.mjs),
which holds the mark geometry. If the mark changes, update the path data there
and in both `BrandMark.tsx` files, then run (no Node needed on the host):

```sh
MSYS_NO_PATHCONV=1 docker run --rm -v "$PWD:/repo" node:24-alpine sh -c '
  mkdir /tools && cd /tools && npm init -y >/dev/null &&
  npm i --no-audit --no-fund opentype.js@1.3.4 @resvg/resvg-js@2.6.2 @fontsource/manrope@5.3.0 @fontsource/inter@5.3.0 &&
  cp /repo/scripts/brand/render-brand-assets.mjs . && node render-brand-assets.mjs /repo'
```

(`MSYS_NO_PATHCONV=1` is only needed in Git Bash on Windows.)
