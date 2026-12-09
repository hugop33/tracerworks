import { Lock } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { type ControllerRenderProps, useForm } from "react-hook-form";
import {
  Button,
  Card,
  CardContent,
  CardFooter,
  Form,
  FormControl,
  FormField,
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  ToggleGroup,
  ToggleGroupItem,
} from "ui";
import { FormItemLayout } from "ui-patterns/form/FormItemLayout/FormItemLayout";

import { type Setting, type SettingsJson, postSettings, reasonOf } from "@/api";
import { HUE_NAMES, HUES } from "@/live/projects";
import { ago } from "@/settings/ago";
import { changesOf, fieldName, fieldValue, initialValues, shown, type Values } from "@/settings/form";
import { ListSheet } from "@/settings/ListSheet";
import { TEXTS } from "@/texts";

/**
 * A SECTION'S CARD (spec tracerworks-dev#123, previews k2 to k5): a
 * `FormItemLayout` row per setting, the label and its phrase on the left,
 * the kit's control on the right — `Switch`, `InputGroup` with its unit,
 * `Select` —, and the footer « Cancel / Save changes », live once a value
 * changed. Save sends the card's changed values alone; `serve`'s answer is
 * the page's new reading, a refusal is said under the card. A locked card
 * (the files' lines) has no footer and no control.
 */

type Field = ControllerRenderProps<Values, string>;

function Control({
  setting,
  field,
  onEdit,
  onPin,
}: {
  readonly setting: Setting;
  readonly field: Field;
  readonly onEdit: () => void;
  /** The value shown, chosen as it is: a project's colour of its rank, kept when the projects move. */
  readonly onPin: () => void;
}) {
  if (setting.kind === "list") {
    // its count, and its panel (ticket #128, preview k6)
    return (
      <div className="flex items-center gap-3">
        <span data-count="" className="text-sm text-foreground-light">
          {shown(setting, field.value)}
        </span>
        <Button type="button" variant="default" onClick={onEdit} aria-label={`${TEXTS.page.edit} ${setting.label}`}>
          {TEXTS.page.edit}
        </Button>
      </div>
    );
  }
  if (setting.kind === "bool") {
    return <Switch checked={Boolean(field.value)} onCheckedChange={field.onChange} aria-label={setting.label} />;
  }
  if (setting.kind === "choice") {
    return (
      <Select value={String(field.value)} onValueChange={field.onChange}>
        <SelectTrigger className="w-40" aria-label={setting.label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {(setting.choices ?? []).map((choice) => (
            <SelectItem key={choice} value={choice}>
              {choice}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  if (setting.kind === "colour") {
    // the 8 pastels (spec tracerworks-dev#157): a swatch each, its name said
    return (
      <ToggleGroup
        type="single"
        value={String(field.value)}
        // a click on the swatch shown gives "": pinned, when it is not set yet
        onValueChange={(v: string) => (v ? field.onChange(v) : !setting.set && onPin())}
        aria-label={setting.label}
        className="flex-wrap justify-end"
      >
        {(setting.choices ?? HUE_NAMES).map((name) => (
          <ToggleGroupItem key={name} value={name} data-swatch={name} aria-label={name} title={name} className="size-7 rounded-full p-0 data-[state=on]:ring-2 data-[state=on]:ring-foreground">
            <span aria-hidden="true" className="size-4 rounded-full" style={{ background: HUES[HUE_NAMES.indexOf(name as (typeof HUE_NAMES)[number])] }} />
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    );
  }
  if (setting.kind === "text") {
    // its rule under the field (spec tracerworks-dev#157)
    return (
      <div className="flex w-full max-w-80 flex-col items-end gap-1">
        <InputGroup>
          <InputGroupInput name={field.name} aria-label={setting.label} value={String(field.value)} onChange={(event) => field.onChange(event.target.value)} onBlur={field.onBlur} className="font-mono" />
        </InputGroup>
        <p data-rule="" className="text-right text-xs text-foreground-lighter">
          {setting.description}
        </p>
      </div>
    );
  }
  if (setting.kind === "fixed") {
    return (
      <InputGroup className="w-full max-w-80">
        <InputGroupInput readOnly value={String(setting.value)} aria-label={setting.label} className="font-mono text-xs" />
        <InputGroupAddon align="inline-end">
          <Lock size={14} aria-label={TEXTS.page.locked} />
        </InputGroupAddon>
      </InputGroup>
    );
  }
  return (
    <InputGroup className="w-full max-w-80">
      <InputGroupInput
        type="number"
        inputMode="numeric"
        step={1}
        name={field.name}
        aria-label={setting.label}
        min={setting.minimum ?? undefined}
        max={setting.maximum ?? undefined}
        value={String(field.value)}
        placeholder={setting.default === null ? TEXTS.page.none : undefined}
        onChange={(event) => field.onChange(event.target.value)}
        onBlur={field.onBlur}
      />
      {setting.unit !== "" && (
        <InputGroupAddon align="inline-end">
          <InputGroupText>{setting.unit}</InputGroupText>
        </InputGroupAddon>
      )}
    </InputGroup>
  );
}

/** Under the label: its phrase, when it takes effect, and what a value set here hides. */
function Description({
  setting,
  machine,
  onBack,
}: {
  readonly setting: Setting;
  readonly machine: boolean;
  readonly onBack: () => void;
}) {
  const when = setting.holds === null ? "" : TEXTS.page.holds[setting.holds];
  // a text's phrase is its rule, under its field
  const phrase = [setting.kind === "text" ? "" : setting.description, when].filter(Boolean).join(" ");
  // what « back » gives: the machine's default; a project's file, or what
  // the machine sets for every project (spec tracerworks-dev#123)
  const fromMachine = setting.default_source === "machine";
  const C = TEXTS.page.changed;
  const hidden = machine ? C.default : fromMachine ? C.machine : C.projectFile;
  const back = machine ? C.useDefault : fromMachine ? C.useMachine : C.useProjectFile;
  return (
    <>
      {phrase}
      {setting.set && (
        // one quiet line (03/12): a yellow dot, when, what it hides, and the way back
        <span data-changed-here="" className="mt-[3px] flex flex-wrap items-center gap-x-[6px] text-[11px] text-foreground-lighter">
          <span aria-hidden="true" className="inline-block size-[6px] shrink-0 rounded-full bg-term-yellow" />
          <span className="text-term-yellow">{setting.set_at == null ? C.here : C.ago(ago(setting.set_at, Date.now() / 1000))}</span>
          <span>
            · {hidden}: {shown(setting, setting.default)}
          </span>
          <button type="button" onClick={onBack} className="ml-[4px] underline decoration-term-idle underline-offset-[3px] hover:text-foreground">
            {back}
          </button>
        </span>
      )}
    </>
  );
}

export function SettingsCard({
  rows,
  project,
  onSaved,
  sought = null,
}: {
  readonly rows: readonly Setting[];
  /** None: the machine's settings. */
  readonly project: string | null;
  /** `serve`'s answer: the page reads it at once. */
  readonly onSaved: (data: SettingsJson) => void;
  /** The setting the search opened the page at (ticket #129): its row marked. */
  readonly sought?: string | null;
}) {
  const initial = useMemo(() => initialValues(rows), [rows]);
  // what the card was drawn from: a new reading resets a card left untouched
  const drawn = JSON.stringify(initial);
  const form = useForm<Values>({ defaultValues: initial });
  const [cleared, setCleared] = useState<ReadonlySet<string>>(new Set());
  const [pinned, setPinned] = useState<ReadonlySet<string>>(new Set());
  const [said, setSaid] = useState<{ readonly ok: boolean; readonly text: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [list, setList] = useState<Setting | null>(null);
  const dirty = form.formState.isDirty || cleared.size > 0 || pinned.size > 0;
  const locked = rows.every((s) => s.kind === "fixed");

  useEffect(() => {
    // a new reading: the values set elsewhere meanwhile (another tab, another
    // operator), never what the operator is typing — else « Save changes »
    // would send the untouched ones back as they were drawn
    form.reset(JSON.parse(drawn) as Values, { keepDirtyValues: true });
  }, [drawn]);

  const cancel = () => {
    form.reset(initial);
    setCleared(new Set());
    setPinned(new Set());
    setSaid(null);
  };

  const save = async (values: Values) => {
    const body = changesOf(rows, values, cleared, pinned);
    if ("error" in body) {
      setSaid({ ok: false, text: body.error });
      return;
    }
    setSending(true);
    try {
      const answer = await postSettings(body.changes, project);
      setCleared(new Set());
      setPinned(new Set());
      form.reset(values);
      setSaid({ ok: true, text: TEXTS.page.saved });
      onSaved(answer);
    } catch (error) {
      setSaid({ ok: false, text: reasonOf(error) });
    } finally {
      setSending(false);
    }
  };

  return (
    <Form {...form}>
      <form data-card="" noValidate onSubmit={form.handleSubmit(save)}>
        <Card>
          {rows.map((setting) => (
            <CardContent
              key={setting.key}
              data-setting={setting.key}
              data-sought={setting.key === sought ? "" : undefined}
              className={setting.key === sought ? "bg-surface-200" : undefined}
            >
              <FormField
                control={form.control}
                name={fieldName(setting.key)}
                render={({ field }) => (
                  <FormItemLayout
                    layout="flex-row-reverse"
                    label={setting.label}
                    description={
                      <Description
                        setting={setting}
                        machine={project === null}
                        onBack={() => {
                          form.setValue(field.name, fieldValue(setting, setting.default), { shouldDirty: true });
                          setCleared((was) => new Set([...was, setting.key]));
                        }}
                      />
                    }
                  >
                    <FormControl>
                      <Control setting={setting} field={field} onEdit={() => setList(setting)} onPin={() => setPinned((was) => new Set([...was, setting.key]))} />
                    </FormControl>
                  </FormItemLayout>
                )}
              />
            </CardContent>
          ))}
          {!locked && (
            <CardFooter className="flex-wrap items-center justify-end gap-2">
              {said?.ok === true && !dirty && (
                <p data-saved="" className="mr-auto text-sm text-foreground-lighter">
                  {said.text}
                </p>
              )}
              {dirty && (
                <Button type="button" variant="default" onClick={cancel}>
                  {TEXTS.page.cancel}
                </Button>
              )}
              <Button type="submit" variant="primary" disabled={!dirty || sending} loading={sending}>
                {TEXTS.page.save}
              </Button>
            </CardFooter>
          )}
        </Card>
        {said?.ok === false && (
          <p role="alert" data-refused="" className="mt-2 text-sm text-destructive">
            {said.text}
          </p>
        )}
      </form>
      <ListSheet
        setting={list}
        scope={project ?? TEXTS.settings.machine}
        project={project}
        onClose={() => setList(null)}
        onSaved={(answer) => {
          setSaid({ ok: true, text: TEXTS.page.saved });
          onSaved(answer);
        }}
      />
    </Form>
  );
}
