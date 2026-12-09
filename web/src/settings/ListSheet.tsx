import { useState } from "react";
import {
  Button,
  Input,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetSection,
  SheetTitle,
} from "ui";
import { ConfirmationModal } from "ui-patterns/Dialogs/ConfirmationModal";

import { type Setting, type SettingsJson, postSettings, reasonOf } from "@/api";
import { itemsOf } from "@/settings/form";
import { TEXTS } from "@/texts";

/**
 * A LIST'S PANEL (spec tracerworks-dev#123, ticket #128, preview k6): the
 * kit's `Sheet`, `size="lg"` — a field per item with « Remove », « Add »,
 * then « Cancel » and « Save changes », which sends the list whole. Closed
 * with changes — Cancel, Escape, the backdrop —, it asks first, as Studio
 * does (`useConfirmOnClose`, `DiscardChangesConfirmationDialog`). An item
 * left blank is not sent; a refusal (a pattern that does not compile) is
 * said in the panel, the list kept as typed.
 */
export function ListSheet({
  setting,
  scope,
  project,
  onClose,
  onSaved,
}: {
  /** The list edited; none: the panel is closed. */
  readonly setting: Setting | null;
  /** The page's name, said under the title. */
  readonly scope: string;
  readonly project: string | null;
  readonly onClose: () => void;
  readonly onSaved: (data: SettingsJson) => void;
}) {
  const [items, setItems] = useState<string[]>(() => itemsOf(setting?.value));
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  // a list opened: its items as read, at once (never a stale list drawn)
  const [opened, setOpened] = useState(setting);
  if (opened !== setting) {
    setOpened(setting);
    setItems(itemsOf(setting?.value));
    setRefused(null);
    setAsking(false);
  }
  const dirty = setting !== null && JSON.stringify(items) !== JSON.stringify(itemsOf(setting.value));

  const close = () => (dirty ? setAsking(true) : onClose());

  const save = async () => {
    if (setting === null) return;
    setSending(true);
    try {
      const kept = items.filter((item) => item.trim() !== "");
      const answer = await postSettings({ [setting.key]: kept }, project);
      onSaved(answer);
      onClose();
    } catch (error) {
      setRefused(reasonOf(error));
    } finally {
      setSending(false);
    }
  };

  return (
    <Sheet open={setting !== null} onOpenChange={(open) => !open && close()}>
      <SheetContent size="lg" className="flex flex-col gap-0" data-list-sheet={setting?.key ?? ""}>
        {setting !== null && (
          <>
            <SheetHeader>
              <SheetTitle>{setting.label}</SheetTitle>
              <SheetDescription>
                {scope} · {setting.description}
                {setting.patterns ? ` ${TEXTS.page.patterns}` : ""}
              </SheetDescription>
            </SheetHeader>
            <SheetSection className="flex-1 space-y-2 overflow-auto">
              {items.map((item, n) => (
                <div key={n} data-item="" className="flex items-center gap-2">
                  <Input
                    value={item}
                    aria-label={TEXTS.page.item(setting.label, n + 1)}
                    className="font-mono text-xs"
                    onChange={(event) =>
                      setItems((was) => was.map((one, at) => (at === n ? event.target.value : one)))
                    }
                  />
                  <Button
                    type="button"
                    variant="default"
                    onClick={() => setItems((was) => was.filter((_, at) => at !== n))}
                  >
                    {TEXTS.page.remove}
                  </Button>
                </div>
              ))}
              <Button type="button" variant="dashed" className="w-full" onClick={() => setItems((was) => [...was, ""])}>
                {TEXTS.page.add}
              </Button>
              {refused !== null && (
                <p role="alert" data-refused="" className="text-sm text-destructive">
                  {refused}
                </p>
              )}
            </SheetSection>
            <SheetFooter>
              <Button type="button" variant="default" onClick={close}>
                {TEXTS.page.cancel}
              </Button>
              <Button type="button" variant="primary" disabled={!dirty || sending} loading={sending} onClick={save}>
                {TEXTS.page.save}
              </Button>
            </SheetFooter>
          </>
        )}
        <ConfirmationModal
          visible={asking}
          title={TEXTS.page.discardTitle}
          description={TEXTS.page.discardDescription}
          cancelLabel={TEXTS.page.keepEditing}
          confirmLabel={TEXTS.page.discard}
          variant="destructive"
          onCancel={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            onClose();
          }}
        />
      </SheetContent>
    </Sheet>
  );
}
