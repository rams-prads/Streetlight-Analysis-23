import { RtiReturn, RtiReturnDetail, RtiReturnFigures } from '../../core/models/grv.model';
import { PjTone } from '../../shared/ui';

/** Where a quarterly or annual RTI return stands. */
export function returnTag(r: Pick<RtiReturn, 'status' | 'late'>): { tone: PjTone; text: string } {
  if (r.status === 'FILED') return { tone: 'done', text: 'Filed' };
  if (r.status === 'RUNNING') return { tone: 'neutral', text: 'Not ended yet' };
  return r.late ? { tone: 'problem', text: 'Late' } : { tone: 'pending', text: 'To file' };
}

type Row = { label: string; value: number; money?: boolean };

/** The return's lines, in the order the Information Commission's form asks for them. One list for the page, the print and the file. */
export function returnParts(f: RtiReturnFigures): { heading: string; rows: Row[] }[] {
  const a = f.applications;
  const appeal = (x: RtiReturnFigures['appeals']['first']): Row[] => [
    { label: 'Open at the start', value: x.opening }, { label: 'Received', value: x.received }, { label: 'Allowed', value: x.allowed },
    { label: 'Allowed in part', value: x.partly }, { label: 'Dismissed', value: x.dismissed }, { label: 'Open at the end', value: x.closing }];
  return [
    { heading: 'Applications', rows: [
      { label: 'Open at the start', value: a.opening }, { label: 'Received', value: a.received }, { label: 'Transferred to other authorities', value: a.transferred },
      { label: 'Information given in full', value: a.granted }, { label: 'Given in part', value: a.partly }, { label: 'Refused', value: a.refused },
      { label: 'Open at the end', value: a.closing }] },
    { heading: 'Of these', rows: [
      { label: 'Answered after the time limit', value: a.late }, { label: 'Deemed refusals: no reply in time', value: a.deemedRefusals },
      { label: 'Received on life or liberty', value: a.lifeLiberty }, { label: 'Received from people below the poverty line', value: a.bpl },
      { label: 'Notices to third parties', value: a.thirdPartyNotices }] },
    { heading: 'First appeals', rows: appeal(f.appeals.first) },
    { heading: 'Second appeals to the Commission', rows: appeal(f.appeals.second) },
    { heading: 'Charges collected', rows: [
      { label: 'Application fees', value: f.charges.application, money: true }, { label: 'Copies and other costs', value: f.charges.copies, money: true }] },
    { heading: 'Penalties and disciplinary action', rows: [
      { label: 'Penalties the Commission imposed', value: f.penalties.count }, { label: 'Their amount', value: f.penalties.amount, money: true },
      { label: 'Recovered in this period', value: f.penalties.recovered, money: true }, { label: 'Disciplinary action recommended', value: f.penalties.disciplinary }] },
  ];
}

export const UNIT_COLUMNS: { key: 'opening' | 'received' | 'transferred' | 'granted' | 'partly' | 'refused' | 'late' | 'closing'; label: string }[] = [
  { key: 'opening', label: 'Open at the start' }, { key: 'received', label: 'Received' }, { key: 'transferred', label: 'Transferred' },
  { key: 'granted', label: 'Given in full' }, { key: 'partly', label: 'In part' }, { key: 'refused', label: 'Refused' },
  { key: 'late', label: 'Late' }, { key: 'closing', label: 'Open at the end' },
];

/** One value of a CSV file. Text a spreadsheet would run as a formula is kept as text. */
function cell(v: string | number): string {
  const s = typeof v === 'string' && /^[=+\-@\t\r]/.test(v) ? `'${v}` : String(v);
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function returnCsv(r: RtiReturnDetail): string {
  const lines: (string | number)[][] = [['RTI return', r.label], ['From', r.from], ['To', r.to]];
  if (r.status === 'FILED') lines.push(['Filed on', r.filedOn || ''], ['Reference', r.reference || '']);
  for (const p of returnParts(r.figures)) {
    lines.push([], [p.heading]);
    for (const x of p.rows) lines.push([x.label, x.money ? x.value.toFixed(2) : x.value]);
  }
  lines.push([], ['Refused under', 'Times used'], ...r.figures.grounds.map((g) => [`Section ${g.code}`, g.count]));
  lines.push([], ['Unit', ...UNIT_COLUMNS.map((c) => c.label)], ...r.figures.units.map((u) => [u.nameEn, ...UNIT_COLUMNS.map((c) => u[c.key])]));
  return '\ufeff' + lines.map((l) => l.map(cell).join(',')).join('\r\n') + '\r\n';
}
