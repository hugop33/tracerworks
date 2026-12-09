/**
 * THE BRAND (spec tracerworks-dev#157, ticket #161, 03/12): the plane
 * taking off — Material Symbols' `flight_takeoff`, rounded and filled,
 * untouched: its `viewBox` and its path are those of
 * `rounded/flight_takeoff-fill.svg` in the npm package
 * `@material-symbols/svg-400` 0.49.0. Material Symbols © Google, under the
 * Apache License 2.0: `LICENSE-material-symbols`, beside this file, is the
 * package's `LICENSE` as it came.
 *
 * A lucide icon's props, so that `Mark` draws it as any other; always
 * filled, in `currentColor` (`fill` and `strokeWidth` are ignored).
 */
import { forwardRef } from "react";
import type { LucideIcon, LucideProps } from "lucide-react";

/** The path of `flight_takeoff`, rounded, filled; the favicon of `index.html` draws the same. */
export const FLIGHT_TAKEOFF_PATH =
  "M822-501 230-342q-20 5-38-2.5T163-369L66-530q-8-14-2-29.5T86-580l19-5q8-2 16.5-.5T136-579l103 87 165-45-177-236q-13-17-6-38.5t28-26.5l18-5q10-2 19.5 0t17.5 9l294 246 184-50q29-7 53.5 8t32.5 44q8 28-5.5 52.5T822-501ZM150-120q-13 0-21.5-8.5T120-150q0-13 8.5-21.5T150-180h660q13 0 21.5 8.5T840-150q0 13-8.5 21.5T810-120H150Z";

const FlightTakeoff = forwardRef<SVGSVGElement, Omit<LucideProps, "ref">>(function FlightTakeoff(
  // a lucide icon's own props, never laid on the svg
  { size = 24, absoluteStrokeWidth: _absolute, fill: _fill, strokeWidth: _stroke, ...rest },
  ref,
) {
  return (
    <svg ref={ref} xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 -960 960 960" fill="currentColor" data-icon="flight-takeoff" {...rest}>
      <path d={FLIGHT_TAKEOFF_PATH} />
    </svg>
  );
}) as LucideIcon;

export default FlightTakeoff;
