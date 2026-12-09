/**
 * THE OLD PAGE'S COMPACT TEXTS (spec tracerworks-dev#147, « tailles
 * compactes »): what `dashboard.html` before #143 wrote under its header, in
 * the app's base of 12.5 px mono (`ecarts.css`). Factory's column heads and
 * hints are these; Measures' sections, charts and tiles take them from here.
 */

/** A head — a column's, a section's, a chart's, a tile's label (the old page's `.st h3`): 11 px, 600, spaced, upper case, grey. */
export const HEAD = "text-[11px] leading-[16px] font-semibold tracking-[.09em] uppercase text-foreground-lighter";

/** The sentence under a head (the old page's `.hint`): 10.5 px, the dimmer grey. */
export const HINT = "text-[11px] text-term-grey";

/** A small text — a legend, a tile's line under its figure (the old page's `.dim`): 11 px, grey. */
export const DIM = "text-[11px] text-foreground-lighter";
