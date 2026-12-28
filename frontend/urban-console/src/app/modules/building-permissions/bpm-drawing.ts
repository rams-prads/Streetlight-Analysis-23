import { TplAnswer, TplShape } from '../../core/models/tpl.model';
import { PjTone } from '../../shared/ui';
import type { BpmFeeLine, BpmRule } from './bpm-utils';

/** What is read from a drawing, what may stand on a plot, and what surveys from above show. */

export interface BpmMeasured {
  plotSqm: number; groundCoverSqm: number; floorAreas: { floor: number; sqm: number }[]; cellarAreas: { floor: number; sqm: number }[]; floors: number; cellars: number; builtUpSqm: number; heightM: number;
  setbackFrontM: number; setbackRearM: number; setbackSideM: number; outside: boolean; parkingSlots: number; smallestSlotSqm: number; evSlots: number; stairs: number[]; exits: number[]; rainPits: number; solarSqm: number; unit: string;
}
export interface BpmPlanLine { code: string; closed: boolean; points: [number, number][] }
export interface BpmPlan { shapes: BpmPlanLine[]; fronts: [number, number][][] }
export interface BpmDrawing { id: string; appNo: string | null; fileName: string | null; addedBy: string; addedAt: string; measured: BpmMeasured; report: BpmRule[]; plan?: BpmPlan }
export interface BpmDrawingSetup { isSample?: boolean; layers: { code: string; name: string; en: string; need?: boolean }[]; rules: BpmDrawingRules }
interface BpmWays { fromHeightM: number; least: number; widthM: number }
export interface BpmDrawingRules { baySqm: number; stairs: BpmWays[]; exits: BpmWays[]; solar: { uses: string[]; fromBuiltUpSqm: number; roofPct: number }; ev: { fromSlots: number; pct: number } }

/** About the largest building the rules allow on a plot, and what it costs to apply for. */
export interface BpmLargest {
  use: string; plotSqm: number; floors: number; heightM: number; groundCoverSqm: number; builtUpSqm: number; front: number; back: number; side: number; parking: number; route: string; fee: number;
  /** Added where the plot is not in an approved layout. */
  outsideLayout: number; feeLines: BpmFeeLine[]; feesAreSample: boolean; nocs: string[];
}
export interface BpmPlace { known: boolean; plan: TplAnswer | null; largest: BpmLargest | null; rights: { tdrNo: string; leftSqm: number }[] }

export interface BpmSurvey {
  surveyNo: string; kind: string; kindText: string; source: string; takenOn: string; accuracyM: number; heightAccuracyM: number; outlines: number; known: number; problems: string[]; loadedBy: string; loadedAt: string; counts: Record<string, number>; waiting: number;
}
export interface BpmFindRow { code: string; en: string; approved: number; measured: number; seen: number; pct: number; state: string }
export interface BpmFind {
  id: string; surveyNo: string; appNo: string | null; permitNo: string | null; name: string; address: string | null; state: string; stateText: string; lat: number; lng: number; shape: any; areaSqm: number; heightM: number | null; rows: BpmFindRow[];
  limits: { name: string; group: string; approximate: boolean; sharePct: number }[]; answer: 'SENT' | 'LEFT' | null; note: string | null; caseNo: string | null; answeredBy: string | null; answeredAt: string | null;
}

/** The form's fields a drawing fills in. */
export const DRAWN = ['plotSqm', 'groundCoverSqm', 'floors', 'cellars', 'builtUpSqm', 'heightM', 'setbackFrontM', 'setbackRearM', 'setbackSideM', 'parkingSlots'] as const;
export const DRAWING_UNITS = [{ value: 'M', text: 'Metres' }, { value: 'MM', text: 'Millimetres' }, { value: 'CM', text: 'Centimetres' }, { value: 'FT', text: 'Feet' }, { value: 'IN', text: 'Inches' }];

const n = (v: number, unit = '') => `${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}${unit}`;
const many = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;
const widths = (l: number[], one: string) => (l.length ? `${many(l.length, one)}, ${l.length > 1 && l[0] !== l[l.length - 1] ? `${n(l[l.length - 1])} to ${n(l[0])}` : n(l[0])} m wide` : 'None drawn');

/** What was measured, in words, for a person to compare with the drawing in front of them. */
export const measuredShort = (d: { measured: BpmMeasured }) => `${n(d.measured.builtUpSqm, ' sq m')} on ${many(d.measured.floors, 'floor')}, ${n(d.measured.heightM, ' m')} tall`;

export function measuredLines(m: BpmMeasured): { label: string; value: string }[] {
  return [
    { label: 'Plot', value: n(m.plotSqm, ' sq m') }, { label: 'Ground covered', value: n(m.groundCoverSqm, ' sq m') }, { label: 'Built-up area', value: `${n(m.builtUpSqm, ' sq m')} on ${many(m.floors, 'floor')}` },
    ...(m.cellars ? [{ label: 'Cellars', value: `${m.cellars}, ${n(m.cellarAreas.reduce((t, c) => t + c.sqm, 0), ' sq m')}` }] : []), { label: 'Height', value: n(m.heightM, ' m') },
    { label: 'Gaps', value: `front ${n(m.setbackFrontM)} m, rear ${n(m.setbackRearM)} m, sides ${n(m.setbackSideM)} m` },
    { label: 'Parking', value: m.parkingSlots ? `${many(m.parkingSlots, 'space')}${m.evSlots ? `, ${m.evSlots} with a charging point` : ''}` : 'None drawn' },
    { label: 'Staircases', value: widths(m.stairs, 'staircase') }, { label: 'Ways out', value: widths(m.exits, 'exit') }, { label: 'Rainwater', value: m.rainPits ? many(m.rainPits, 'pit') : 'None drawn' },
    ...(m.solarSqm ? [{ label: 'Solar panels', value: n(m.solarSqm, ' sq m') }] : []),
  ];
}

export const PLAN_KEY: { code: string; en: string }[] = [
  { code: 'PLOT', en: 'Plot' }, { code: 'FRONT', en: 'Front, on the road' }, { code: 'ROAD', en: 'Road' }, { code: 'BUILDING', en: 'Building' }, { code: 'PARKING', en: 'Parking' }, { code: 'EV', en: 'Charging point' }, { code: 'RAIN', en: 'Rainwater pit' },
  { code: 'SOLAR', en: 'Solar panels' }, { code: 'EXIT', en: 'Way out' },
];
/** The order they are painted in: what lies on the roof over the building, the ways out over everything. */
const PAINT = ['ROAD', 'PLOT', 'BUILDING', 'PARKING', 'EV', 'RAIN', 'SOLAR', 'EXIT'];

export interface PlanPicture { box: string; wide: number; paths: { code: string; d: string }[]; fronts: string; bar: { x1: number; x2: number; y: number; text: string }; key: { code: string; en: string }[] }

/** The site plan as an SVG picture. A drawing counts upwards and a screen downwards, so heights are turned over; a yard inside a building stays open. */
export function planPicture(p: BpmPlan): PlanPicture {
  const plot = p.shapes.find((s) => s.code === 'PLOT')?.points || [[0, 0], [1, 1]] as [number, number][];
  const side = (i: 0 | 1, pick: (...v: number[]) => number) => pick(...plot.map((q) => q[i]));
  const x0 = side(0, Math.min), x1 = side(0, Math.max), y0 = side(1, Math.min), y1 = side(1, Math.max), pad = Math.max(x1 - x0, y1 - y0) * 0.16;
  const path = (s: { points: [number, number][]; closed?: boolean }) => 'M' + s.points.map(([x, y]) => `${+x.toFixed(2)} ${+(-y).toFixed(2)}`).join('L') + (s.closed ? 'Z' : '');
  const step = [1, 2, 5, 10, 20, 50, 100, 200].find((v) => v >= (x1 - x0) / 5) || 500;
  const has = new Set([...p.shapes.map((s) => s.code), ...(p.fronts.length ? ['FRONT'] : [])]);
  return {
    box: [x0 - pad, -y1 - pad * 0.4, x1 - x0 + 2 * pad, y1 - y0 + pad * 2.05].map((v) => +v.toFixed(2)).join(' '), wide: x1 - x0 + 2 * pad,
    paths: PAINT.filter((c) => has.has(c)).map((code) => ({ code, d: p.shapes.filter((s) => s.code === code).map(path).join('') })), fronts: p.fronts.map((f) => path({ points: f })).join(''),
    bar: { x1: x0, x2: x0 + step, y: -y0 + pad * 1.4, text: `${step} m` }, key: PLAN_KEY.filter((k) => has.has(k.code)),
  };
}

export const FIND_LOOK: Record<string, { tone: PjTone; tint: string }> = {
  NO_PERMIT: { tone: 'problem', tint: '--pj-problem-ink' }, BEYOND: { tone: 'problem', tint: '--pj-problem-ink' }, OVER: { tone: 'pending', tint: '--pj-saffron' }, EARLY: { tone: 'pending', tint: '--pj-saffron' }, OK: { tone: 'done', tint: '--pj-done-ink' },
};
export const findTag = (f: BpmFind): { text: string; tone: PjTone } => (f.answer === 'SENT' ? { text: 'With Town Planning', tone: 'info' } : f.answer === 'LEFT' ? { text: 'Nothing to do', tone: 'neutral' } : { text: f.stateText, tone: FIND_LOOK[f.state]?.tone || 'neutral' });

/** What an outline shows against its permit: "Ground covered: 402 sq m, 272 permitted (+44%)". */
export function findLines(f: BpmFind): { label: string; value: string }[] {
  if (!f.rows.length) return [{ label: 'Ground covered', value: n(f.areaSqm, ' sq m') }, ...(f.heightM ? [{ label: 'Height', value: n(f.heightM, ' m') }] : [])];
  return f.rows.map((r) => { const unit = r.code === 'HEIGHT' ? ' m' : ' sq m'; return { label: r.en, value: `${n(r.seen, unit)}, ${n(r.approved, unit)} permitted${r.state === 'OK' ? '' : ` (${r.pct > 0 ? '+' : ''}${n(r.pct)}% at least)`}` }; });
}

/** The outlines for the map, in the colour of what was found. */
export function findShapes(rows: BpmFind[]): TplShape[] {
  return rows.filter((f) => f.shape).map((f) => ({ id: f.id, geometry: f.shape, label: `${f.name}: ${findTag(f).text.toLowerCase()}`, tint: f.answer ? '--pj-slate' : FIND_LOOK[f.state]?.tint }));
}

/** The same, each with a dot as well: on a map of the whole city an outline alone is too small to see. */
export function findPins(rows: BpmFind[]): TplShape[] {
  return rows.filter((f) => f.shape).flatMap((f) => {
    const [shape] = findShapes([f]);
    return [shape, { ...shape, geometry: { type: 'Point', coordinates: [f.lng, f.lat] } as any, problem: !f.answer && ['NO_PERMIT', 'BEYOND'].includes(f.state) }];
  });
}

export function saveBlob(blob: Blob, name: string): void {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
