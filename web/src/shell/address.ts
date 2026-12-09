/**
 * THE ADDRESSES OF BEFORE (spec tracerworks-dev#130): the page at `/` had
 * its tabs in the fragment — `#factory`, `#measures`, `#github`, their
 * French names of before, Trends and Quality that became Measures (#1821),
 * `#settings[/<slug>]` (#123). `/` now leads to the app keeping the
 * fragment: each opens its screen here. An unknown one opened Factory, as
 * it still does; an address of the app's own (`#/…`) is left as it is.
 */
const SCREENS: Readonly<Record<string, string>> = {
  factory: "factory",
  usine: "factory",
  measures: "measures",
  mesures: "measures",
  trends: "measures",
  tendances: "measures",
  quality: "measures",
  qualite: "measures",
  github: "github",
};

/** The app's address for a fragment of the page of before, or null when it is the app's own. */
export function oldAddress(hash: string): string | null {
  const id = hash.replace(/^#/, "").toLowerCase();
  if (!id || id.startsWith("/")) return null;
  const settings = /^settings(?:\/([a-z0-9][a-z0-9-]*))?$/.exec(id);
  if (settings) return settings[1] ? `#/settings/${settings[1]}` : "#/settings";
  return `#/${SCREENS[id] ?? "factory"}`;
}
