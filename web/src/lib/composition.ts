/**
 * Whether a key belongs to an IME or dead-key composition (taken from an earlier app built on the kit).
 *
 * Enter, Space or Tab also VALIDATE a composed character — a Japanese, Chinese
 * or Korean one chosen in an input method, a dead-key accent on a Mac. A text
 * field that acts on such a key returns first while this holds, without
 * `preventDefault`: the browser finishes the composition, and the next key,
 * the composition done, acts as it always has.
 *
 * `isComposing` OR `keyCode` 229: Safari sets `isComposing` back to false
 * before the Enter that validates (WebKit bug 165004), but still announces
 * that key as 229, « being processed by an input method ».
 */
export type ComposingKey = {
  readonly isComposing: boolean;
  readonly keyCode: number;
};

/** `keyCode` of a key an input method is processing. */
const IME_PROCESSING = 229;

/** Pass the native event (`event.nativeEvent` under React): a real one fits. */
export function composing(event: ComposingKey): boolean {
  return event.isComposing || event.keyCode === IME_PROCESSING;
}
