import type { ShapeGeometry } from '../../shared/ui/shape-map.component';
import { dateText } from '../../shared/format/pj-format';
import { MODE_TEXT, num, rupees, sqMetres } from './tpl-utils';

export type TplPaperKind = 'receipt' | 'document' | 'notice' | 'taking' | 'tdr';

/** A printed paper, ready to draw: both languages on every line, as each paper goes to people who read one or the other. */
export interface TplPaper {
  heading: string;
  te: string;
  facts: { en: string; te: string; value: string }[];
  lead: string[];
  rows: { en: string; te: string; value: string }[];
  sums: { text: string; value: string; tone?: 'total' }[];
  notes: string[];
  plot?: ShapeGeometry | null;
  signedBy?: string;
  void?: string;
  /** For the page that checks it is genuine. */
  check?: { no: string; code: string };
}

export const PAPER_PATH: Record<TplPaperKind, (no: string) => string> = { receipt: (no) => `/receipts/${encodeURIComponent(no)}`, document: (no) => `/cases/${encodeURIComponent(no)}/paper`,
  notice: (no) => `/notices/${encodeURIComponent(no)}/paper`, taking: (no) => `/takings/${encodeURIComponent(no)}/paper`, tdr: (no) => `/tdrs/${encodeURIComponent(no)}/paper` };

const facts = (rows: [string, string, string | number | null | undefined][]) => rows.filter(([, , v]) => v != null && v !== '').map(([en, te, v]) => ({ en, te, value: String(v) }));

export function tplPaper(kind: TplPaperKind, x: any): TplPaper {
  if (kind === 'receipt') {
    return {
      heading: 'Receipt', te: 'రసీదు', void: x.status === 'VALID' ? undefined : `This receipt no longer stands. ${x.statusReason || ''}`.trim(), lead: [], rows: [], notes: [],
      facts: facts([['Receipt number', 'రసీదు సంఖ్య', x.receiptNo], ['Date', 'తేదీ', dateText(x.receiptDate)], ['Received from', 'చెల్లించినవారు', x.payerName || x.name], ['For', 'దేనికి', `${x.kindText}, ${x.refNo}`],
        ['Way of paying', 'చెల్లింపు విధానం', MODE_TEXT[x.paymentMode] || x.paymentMode], ['Reference', 'లావాదేవీ సంఖ్య', x.instrumentNo || x.gatewayTxnId], ['Taken by', 'స్వీకరించినవారు', x.channel === 'PORTAL' ? '' : x.collectedBy]]),
      sums: [...(x.parts || []).filter((p: any) => num(p.amount)).map((p: any) => ({ text: `${p.textTe} / ${p.text}`, value: rupees(p.amount) })), { text: 'అందిన మొత్తం / Received', value: rupees(x.amount), tone: 'total' as const }, ...(num(x.leftToPay) ? [{ text: 'ఇంకా చెల్లించాల్సినది / Still to pay', value: rupees(x.leftToPay) }] : [])],
      check: { no: x.receiptNo, code: x.verificationCode },
    };
  }
  return {
    heading: x.title, te: x.titleTe,
    facts: facts([['Number', 'సంఖ్య', x.documentNo], ['Date', 'తేదీ', dateText(x.issuedOn)], ['Valid until', 'చెల్లుబాటు', x.validUntil ? dateText(x.validUntil) : ''], ['Issued to', 'వీరికి', [x.person, x.firm].filter(Boolean).join(', ')], ['Place', 'స్థలం', x.address],
      ['Ward', 'వార్డు', x.wardNumber], ['Survey number', 'సర్వే సంఖ్య', x.surveyNo], ['Property', 'ఆస్తి సంఖ్య', x.upin], ['Size of the land', 'స్థల విస్తీర్ణం', sqMetres(x.areaSqm)]]),
    lead: [x.saysTe, x.says].filter(Boolean), rows: (x.rows || []).map((r: any) => ({ en: r.label, te: r.labelTe || '', value: String(r.value) })), sums: [], notes: x.notes || [], plot: x.plot, signedBy: x.signedBy,
    check: x.code ? { no: x.documentNo, code: x.code } : undefined,
  };
}

/** The outline of a plot as an SVG path in a 100 by 70 box, true to its shape, with north up. */
export function outlineOf(g: ShapeGeometry | null | undefined): string {
  if (!g || !['Polygon', 'MultiPolygon', 'LineString'].includes(g.type)) return '';
  const rings: number[][][] = g.type === 'Polygon' ? g.coordinates : g.type === 'LineString' ? [g.coordinates] : g.coordinates.flat();
  const all = rings.flat(), lat = all.reduce((s, p) => s + p[1], 0) / all.length, k = Math.cos((lat * Math.PI) / 180), xs = all.map((p) => p[0] * k), ys = all.map((p) => p[1]);
  const x0 = Math.min(...xs), y1 = Math.max(...ys), w = Math.max(...xs) - x0 || 1e-9, h = y1 - Math.min(...ys) || 1e-9, s = Math.min(90 / w, 60 / h), dx = (100 - w * s) / 2, dy = (70 - h * s) / 2;
  return rings.map((r) => r.map((p, i) => `${i ? 'L' : 'M'}${(dx + (p[0] * k - x0) * s).toFixed(1)} ${(dy + (y1 - p[1]) * s).toFixed(1)}`).join('') + (g.type === 'LineString' ? '' : 'Z')).join('');
}
