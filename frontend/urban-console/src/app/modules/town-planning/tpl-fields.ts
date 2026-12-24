import { TplAction, TplField } from '../../core/models/tpl.model';
import { Ask, AskField, AskKind, AskValues } from '../../shared/register';
import { pointsOfShape } from '../../shared/ui/shape-map.component';

/** Asked only when each named answer is one of the values given. */
export function whenOf(when: Record<string, any> | undefined): ((v: AskValues) => boolean) | undefined {
  if (!when) return undefined;
  return (v) => Object.entries(when).every(([k, want]) => (Array.isArray(want) ? want.includes(v[k]) : v[k] === want));
}

/** The server says what a step asks; this makes the console's form of it, in the person's language. */
export function fieldsOf(fields: TplField[], te = false): AskField[] {
  return fields.map((f) => ({
    key: f.key, label: (te && f.labelTe) || f.label, kind: f.kind as AskKind, hint: te ? f.hintTe : f.hint, optional: f.optional, none: f.none, missing: te ? undefined : f.missing, min: f.min, max: f.max, shape: f.shape, photo: f.photo, place: f.place,
    value: f.kind === 'shape' ? pointsOfShape(f.value) : f.value, options: f.options?.map((o) => ({ value: o.value, text: (te && o.textTe) || o.text, help: o.help })), when: whenOf(f.when),
  }));
}

/** One step of an application as a form. */
export function stepAsk(caseNo: string, a: TplAction, te = false): Ask {
  const label = (te && a.labelTe) || a.label;
  return { heading: label, intro: a.intro || undefined, path: `/cases/${encodeURIComponent(caseNo)}/act/${a.code}`, saveText: label, danger: a.tone === 'danger', te, fields: fieldsOf(a.fields, te), body: (v) => ({ values: v }) };
}

/** A new application of a kind. `known` fills in what the page already knows. */
export function openAsk(form: { kind: string; name: string; nameTe: string; about: string; aboutTe: string; fields: TplField[] }, known: AskValues = {}, te = false, saveText = ''): Ask {
  return {
    heading: (te && form.nameTe) || form.name, intro: (te && form.aboutTe) || form.about, path: `/case-kinds/${form.kind}/open`, saveText: saveText || (te ? 'పంపండి' : 'Send the application'), te,
    fields: fieldsOf(form.fields, te).map((f) => (known[f.key] === undefined ? f : { ...f, value: known[f.key] })), body: (v) => ({ values: v }),
  };
}
