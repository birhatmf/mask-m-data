# Design System Master File — Calcite Edition

> **LOGIC:** Global Source of Truth for Mask Data Web & Desktop interfaces.
> Derived via `ui-ux-pro-max` (Minimalism & Swiss Style, Density 7/10, Motion 1/10) with **Color Scheme 20: Calcite**.

---

**Project:** Mask Data
**Palette:** Calcite (`#DDDCDB`, `#FD7B41`, `#EDBF9B`, `#3C4044`)
**Category:** Enterprise Document Privacy & Redaction Workstation
**Design Dials:** Variance 3/10 (Centered / Minimal) | Motion 1/10 (Subtle) | Density 7/10 (Standard)

---

## Global Rules

### Calcite Color Palette (WCAG 2.2 AA Verified)

| Role | Hex | CSS Variable | Contrast / Usage |
|------|-----|--------------|------------------|
| Primary Surface / Header | `#3C4044` | `--color-charcoal` | Topbar, active dark controls, high-contrast headings (10.5:1 on white) |
| On Charcoal | `#FFFFFF` | `--color-on-charcoal` | Primary text on `#3C4044` surfaces |
| Accent / Brand CTA | `#FD7B41` | `--color-accent` | Primary CTA fill, brand bar, active focus rings, manual redaction box highlight |
| Accent Hover | `#E8652B` | `--color-accent-hover` | Pressed/hover CTA state |
| On Accent (WCAG AA) | `#1B1D1F` | `--color-on-accent` | Crisp charcoal ink on `#FD7B41` (6.4:1 contrast — never low-contrast white on coral) |
| Accent Text (on light) | `#B84512` | `--color-accent-text` | Accessible burnt-calcite text/links on `#FFFFFF` (5.5:1 contrast) |
| Warm Secondary | `#EDBF9B` | `--color-peach` | Secondary pills, highlight borders, manual studio warm badges |
| Warm Tint Surface | `#FCF3EC` | `--color-warm-surface` | Soft peach wash for active tabs, subtle info callouts |
| Mineral Border | `#DDDCDB` | `--color-mineral` | Structural dividers, card borders, subtle pill borders |
| Page Canvas | `#F3F2F0` | `--color-bg` | Warm mineral paper background |
| Card Surface | `#FFFFFF` | `--color-surface` | Crisp elevated work surfaces |
| Muted Surface | `#EAE8E6` | `--color-muted` | Recessed panels, segmented control track, table headers |
| Primary Ink | `#272A2D` | `--color-ink` | Body text (13.8:1 on white) |
| Muted Ink | `#5A5F65` | `--color-ink-muted` | Helper text, metadata (5.9:1 on white) |
| Redaction Ink | `#111315` | `--color-redact` | Permanent redaction preview |
| Success | `#1D6E52` | `--color-success` | High-confidence / verified status (`#EAF6F0` tint) |
| Warning | `#9A5508` | `--color-warning` | Medium-confidence / review needed (`#FEF4E6` tint) |
| Danger | `#B3261E` | `--color-danger` | Errors & destructive actions (`#FDECEB` tint) |

### Typography

- **Font Stack (Zero-Network Offline System Stack):**
  `font-family: "Inter", "Avenir Next", "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif;`
- **Monospace Stack:**
  `font-family: "JetBrains Mono", "SF Mono", "Menlo", "Consolas", monospace;`
- **Constraint:** Strict offline privacy (`Content-Security-Policy: default-src 'self'`); zero external font CDN calls.

### Spacing & Radius Tokens

- `--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-6: 24px`, `--space-8: 32px`
- `--radius-sm: 6px`, `--radius-md: 10px`, `--radius-lg: 14px`, `--radius-pill: 999px`

### Accessibility & UX Mandates (`ui-ux-pro-max`)

- **No emojis as structural icons:** Consistent inline SVG (`stroke-width="1.75"`, `aria-hidden="true"` when beside text).
- **WCAG 2.2 Dragging Movements:** Manual box drawing canvas always pairs drag-to-draw with single-click sidebar controls (relabel, select, delete, undo `Ctrl+Z`, clear).
- **WCAG 2.2 Focus Not Obscured & Focus Appearance:** `scroll-padding-top: 76px;`, `outline: 2px solid #FD7B41; outline-offset: 2px;`.
- **Focusable Error Summary:** Top-of-workspace `role="alert" tabindex="-1"` error container.
- **Compact Labels:** `white-space: nowrap` on pills/chips with clean flex truncation (`min-width: 0`) for filenames.
- **Reduced Motion:** Disable scan animation and smooth scroll under `@media (prefers-reduced-motion: reduce)`.
