import { Observable } from 'rxjs';
import { ShapeBeside, ShapeKind, shapeOfPoints } from '../ui/shape-map.component';
import { asCollection } from './map-file';

/** One step a person can take on a record, as a form: what is asked, and where the answers are sent. */

export interface AskOption { value: string; text: string; help?: string }

export type AskKind = 'text' | 'long' | 'mobile' | 'date' | 'moment' | 'time' | 'number' | 'money' | 'select' | 'choice' | 'many' | 'tick' | 'files' | 'proof' | 'place' | 'rows' | 'shape' | 'mapfile';
export type AskValues = Record<string, any>;

/** One question asked of every row of a `rows` field. */
export interface AskCell { key: string; label: string; kind: 'text' | 'number' | 'select'; options?: AskOption[]; value?: any; optional?: boolean; min?: number; max?: number; when?: (row: AskValues) => boolean }

export interface AskField {
  /** The name it is sent under. A proof is sent as photoRef, latitude and longitude. */
  key: string;
  label: string;
  kind: AskKind;
  hint?: string;
  value?: any;
  optional?: boolean;
  /** For an optional choice: what leaving it empty means, in place of "None". */
  none?: string;
  options?: AskOption[];
  /** For options that come from the server. */
  load?: () => Observable<AskOption[]>;
  /** Letters for text, amounts for numbers, days for dates (yyyy-mm-dd). */
  min?: number | string;
  max?: number | string;
  /** Shown, checked and sent only when this holds. */
  when?: (v: AskValues) => boolean;
  /** The words shown when it is left empty, when the usual ones do not fit. */
  missing?: string;
  /** A moment meant by the city's own clock, wherever the person is: sent as it was typed. */
  cityTime?: boolean;
  /** For a shape: what is drawn on the map. Its answer is the points; what is sent is the shape they make. */
  shape?: ShapeKind | ((v: AskValues) => ShapeKind);
  /** For a proof: whether the photo and the place are needed. */
  photo?: 'needed' | 'optional';
  place?: 'needed' | 'optional';
  /** For a place: where the person should be standing, so the form can say how far off they are. It is sent as lat, lng and accuracyM. */
  near?: { lat: number; lng: number; what: string; withinM: number } | null;
  /** For files: the kinds of file taken, and where a file goes when it is not simply kept with the papers. It then takes one file; a second takes its place. */
  accept?: string;
  send?: (file: File, v: AskValues) => Observable<{ ref: string; name: string }>;
  /** For rows: what is asked of each, and what one is called ("structure"). */
  cells?: AskCell[];
  one?: string;
}

/** What the server works out from the answers so far: a price, whether the place is free. */
export interface AskPreview { rows: { label: string; value: string; strong?: boolean }[]; problem?: string; note?: string; /** Worth knowing, but no reason to stop. */ warn?: string[]; /** What the answers draw, shown on the form's map. */ shapes?: ShapeBeside[] }

export interface Ask {
  heading: string;
  /** A sentence or two above the questions. */
  intro?: string;
  saveText: string;
  danger?: boolean;
  method?: 'post' | 'put';
  /** Where it is sent; from the answers when one of them names the record. */
  path: string | ((v: AskValues) => string);
  fields: AskField[];
  /** Worked out and shown above the buttons once there is enough to go on. `load` gets the answers by name, before `body`. */
  preview?: { ready: (v: AskValues) => boolean; load: (body: any) => Observable<AskPreview> };
  /** Rules over more than one answer: [is it wrong?, the field, what to do]. */
  rules?: (v: AskValues) => [boolean, string, string][];
  /** When what is sent is not simply the answers by name. */
  body?: (v: AskValues) => any;
  /** What to say once it is saved; the server's own message when left out. */
  done?: (answer: any, v: AskValues) => string;
  te?: boolean;
  /** What the photos and papers belong to, when the page's API client cannot know it. */
  uploadTo?: string;
}

/** What a register or a form needs of its module's API client. */
export interface RegisterApi {
  get<T = any>(path: string, query?: Record<string, any>): Observable<T>;
  post<T = any>(path: string, body?: any): Observable<T>;
  put<T = any>(path: string, body: any): Observable<T>;
  upload(blob: Blob, name: string, to?: string): Observable<{ ref: string }>;
}

const NUMBERS: AskKind[] = ['number', 'money'];
const isEmpty = (v: any) => v == null || (Array.isArray(v) ? !v.length : String(v).trim() === '');

/** Every question this names has an answer, as far as it is asked at all: enough to work something out from. */
export function askHas(fields: AskField[], v: AskValues, keys: string[]): boolean {
  return keys.every((k) => { const f = fields.find((x) => x.key === k); return !f || (!!f.when && !f.when(v)) || !isEmpty(v[k]); });
}

/** A row with nothing filled in but what it starts with. */
export function blankRow(f: AskField): AskValues {
  return Object.fromEntries((f.cells || []).map((c) => [c.key, c.value ?? '']));
}

export function cellsOf(f: AskField, row: AskValues): AskCell[] {
  return (f.cells || []).filter((c) => !c.when || c.when(row));
}

export function askStart(fields: AskField[]): AskValues {
  const v: AskValues = {};
  for (const f of fields) {
    if (f.kind === 'rows') { v[f.key] = f.value ?? (f.optional ? [] : [blankRow(f)]); continue; }
    if (f.kind === 'place') { v[f.key] = null; continue; }
    v[f.key] = f.kind === 'proof' ? { photoRef: '', latitude: null, longitude: null } : (f.value ?? (['many', 'files', 'shape', 'mapfile'].includes(f.kind) ? [] : f.kind === 'tick' ? false : ''));
  }
  return v;
}

export function shapeKindOf(f: AskField, v: AskValues): ShapeKind {
  return (typeof f.shape === 'function' ? f.shape(v) : f.shape) || 'point';
}

export function askShown(ask: Ask, v: AskValues): AskField[] {
  return ask.fields.filter((f) => !f.when || f.when(v));
}

function lower(label: string): string {
  return /^[A-Z][a-z]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label;
}

/** What is still wrong, one line per field, in the order asked. */
export function askProblems(ask: Ask, v: AskValues): { fieldId: string; text: string }[] {
  const te = !!ask.te;
  const out: { fieldId: string; text: string }[] = [];
  const add = (f: AskField, text: string) => out.push({ fieldId: f.key, text });
  for (const f of askShown(ask, v)) {
    const x = v[f.key];
    if (f.kind === 'proof') {
      if (f.photo !== 'optional' && !x.photoRef) add(f, te ? 'ఫోటో జతచేయండి' : 'Add the photo');
      if (f.place !== 'optional' && x.latitude == null) add({ ...f, key: `${f.key}-place` }, te ? 'స్థానాన్ని జతచేయండి' : 'Add this phone’s location');
      continue;
    }
    if (f.kind === 'place') {
      if (!f.optional && !x) add(f, 'Add this device’s location');
      continue;
    }
    if (f.kind === 'rows') {
      const one = f.one || 'row', name = (i: number) => (x.length > 1 ? `${one[0].toUpperCase()}${one.slice(1)} ${i + 1}: ` : '');
      if (!x.length && !f.optional) add(f, f.missing || `Add a ${one}`);
      const wrong = x.flatMap((row: AskValues, i: number) => cellsOf(f, row).flatMap((c) => {
        if (isEmpty(row[c.key])) return c.optional ? [] : [`${name(i)}${c.kind === 'select' ? 'choose' : 'enter'} the ${lower(c.label)}`];
        const n = Number(row[c.key]);
        return c.kind === 'number' && (Number.isNaN(n) || (c.min != null && n < c.min) || (c.max != null && n > c.max)) ? [`${name(i)}${lower(c.label)} has to be ${c.max != null ? `from ${c.min ?? 0} to ${c.max}` : `${c.min} or more`}`] : [];
      }));
      if (wrong.length) add(f, wrong[0][0].toUpperCase() + wrong[0].slice(1));
      continue;
    }
    if (f.kind === 'tick') {
      if (!f.optional && !x) add(f, f.missing || (te ? `నిర్ధారించండి: ${f.label}` : `Please confirm: ${f.label}`));
      continue;
    }
    if (f.kind === 'shape') {
      if (!f.optional && !shapeOfPoints(x, shapeKindOf(f, v))) add(f, f.missing || (te ? 'మ్యాప్‌పై గుర్తించండి' : 'Mark it on the map'));
      continue;
    }
    if (isEmpty(x)) {
      if (!f.optional) add(f, f.missing || (te ? `${f.label}: నమోదు చేయండి` : `${['select', 'choice', 'many', 'date', 'moment', 'time'].includes(f.kind) ? 'Choose' : ['files', 'mapfile'].includes(f.kind) ? 'Attach' : 'Enter'} ${/^(the|who|what|why|how|when|where)\b/i.test(f.label) ? lower(f.label) : `the ${lower(f.label)}`}`));
      continue;
    }
    if (f.kind === 'mobile' && !/^[6-9]\d{9}$/.test(String(x).trim())) add(f, te ? '10 అంకెల మొబైల్ సంఖ్య నమోదు చేయండి' : 'Enter a 10-digit mobile number');
    if (NUMBERS.includes(f.kind)) {
      const n = Number(x);
      if (Number.isNaN(n) || (f.min != null && n < Number(f.min)) || (f.max != null && n > Number(f.max))) {
        add(f, f.min != null && f.max != null ? `Enter from ${f.min} to ${f.max}` : f.min != null ? `Enter ${f.min} or more` : f.max != null ? `Enter ${f.max} or less` : 'Enter a number');
      }
    }
    if (['text', 'long'].includes(f.kind) && f.min && String(x).trim().length < Number(f.min)) add(f, te ? `కనీసం ${f.min} అక్షరాలు రాయండి` : `Write ${f.min} letters or more`);
    if (f.kind === 'date' && ((f.min && x < f.min) || (f.max && x > f.max))) add(f, f.min && x < f.min ? (f.missing || 'Choose a later day') : (f.missing || 'Choose an earlier day'));
  }
  for (const [wrong, fieldId, text] of ask.rules?.(v) || []) if (wrong && !out.some((o) => o.fieldId === fieldId)) out.push({ fieldId, text });
  return out;
}

/** The answers as they are sent: text trimmed, nothing as null, a moment in the person's own time as UTC, money kept as text. */
export function askBody(ask: Ask, v: AskValues): any {
  const out: AskValues = {};
  for (const f of askShown(ask, v)) {
    const x = v[f.key];
    if (f.kind === 'proof') Object.assign(out, { photoRef: x.photoRef || null, latitude: x.latitude, longitude: x.longitude });
    else if (f.kind === 'place') out[f.key] = x || null;
    else if (f.kind === 'rows') out[f.key] = x.map((row: AskValues) => Object.fromEntries(cellsOf(f, row).map((c) => [c.key, isEmpty(row[c.key]) ? null : c.kind === 'number' ? Number(row[c.key]) : String(row[c.key]).trim()])));
    else if (f.kind === 'files') out[f.key] = x.map((d: { ref: string }) => d.ref);
    else if (f.kind === 'mapfile') out[f.key] = x.length ? asCollection(x) : null;
    else if (f.kind === 'shape') out[f.key] = shapeOfPoints(x, shapeKindOf(f, v));
    else if (f.kind === 'tick' || f.kind === 'many') out[f.key] = x;
    else if (isEmpty(x)) out[f.key] = null;
    else if (f.kind === 'number') out[f.key] = Number(x);
    else if (f.kind === 'moment') out[f.key] = f.cityTime ? String(x) : new Date(x).toISOString();
    else out[f.key] = String(x).trim();
  }
  return ask.body ? ask.body(out) : out;
}
