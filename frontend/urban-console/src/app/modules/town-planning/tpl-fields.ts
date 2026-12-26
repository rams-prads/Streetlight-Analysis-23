import { map } from 'rxjs/operators';
import { TplAction, TplField, TplForm, TplPreview } from '../../core/models/tpl.model';
import { Ask, AskField, AskKind, AskPreview, AskValues, RegisterApi, askHas } from '../../shared/register';
import { pointsOfShape } from '../../shared/ui/shape-map.component';
import { pieceToken } from './tpl-utils';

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

/** One step on a record as a form; `at` is the record's address. */
export function actAsk(at: string, a: TplAction, te = false): Ask {
  const label = (te && a.labelTe) || a.label;
  return { heading: label, intro: a.intro || undefined, path: `${at}/act/${a.code}`, saveText: label, danger: a.tone === 'danger', te, fields: fieldsOf(a.fields, te), body: (v) => ({ values: v }) };
}

/** One step of an application as a form. */
export const stepAsk = (caseNo: string, a: TplAction, te = false): Ask => actAsk(`/cases/${encodeURIComponent(caseNo)}`, a, te);

/** What the answers come to, in the person's language, with what they draw. */
export function previewOf(p: TplPreview, te = false): AskPreview {
  return {
    rows: p.rows.map((r) => ({ label: (te && r.labelTe) || r.label, value: r.value, strong: r.strong })), problem: p.problem, warn: (te && p.warnTe) || p.warn,
    shapes: p.marked?.filter((m) => m.geometry).map((m) => ({ geometry: m.geometry, tint: pieceToken(m) })),
  };
}

/** Whether there is enough to work a price from: the land is a number or a drawing. */
export function previewReady(form: Pick<TplForm, 'preview'>, fields: AskField[]): (v: AskValues) => boolean {
  const keys = form.preview || [], land = keys.includes('land');
  return (v) => askHas(fields, v, keys.filter((k) => k !== 'land')) && (!land || askHas(fields, v, ['number']) || askHas(fields, v, ['plot']));
}

/** A new application of a kind. `known` fills in what the page already knows; with `api`, the price and the drawing show as the answers are given. */
export function openAsk(form: TplForm, known: AskValues = {}, te = false, saveText = '', api?: RegisterApi): Ask {
  const fields = fieldsOf(form.fields, te).map((f) => (known[f.key] === undefined ? f : { ...f, value: known[f.key] }));
  return {
    heading: (te && form.nameTe) || form.name, intro: (te && form.aboutTe) || form.about, path: `/case-kinds/${form.kind}/open`, saveText: saveText || (te ? 'పంపండి' : 'Send the application'), te, fields, body: (v) => ({ values: v }),
    preview: form.preview && api ? { ready: previewReady(form, fields), load: (v) => api.post<TplPreview>(`/case-kinds/${form.kind}/preview`, { values: v }).pipe(map((p) => previewOf(p, te))) } : undefined,
  };
}
