import { TEXTS } from "@/texts";

/** How long ago a moment was (seconds), for a person: « 12 min ago », « 3 h ago », « 2 d ago ». */
export function ago(at: number, now: number): string {
  const minutes = Math.max(0, Math.round((now - at) / 60));
  if (minutes < 60) return TEXTS.ago.minutes(minutes);
  if (minutes < 60 * 24) return TEXTS.ago.hours(Math.round(minutes / 60));
  return TEXTS.ago.days(Math.round(minutes / (60 * 24)));
}
