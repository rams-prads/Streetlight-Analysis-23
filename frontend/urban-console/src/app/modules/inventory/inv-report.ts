import { InvReport } from '../../core/models/inv.model';

export const percentText = (v: number | null | undefined): string => (v === null || v === undefined ? '–' : `${v}%`);

export interface InvReportRow { part: string; name: string; measure: string; value: string | number }

/** Every figure of the report as a row, for a spreadsheet: plain numbers, one to a line. */
export function reportRows(r: InvReport): InvReportRow[] {
  const out: InvReportRow[] = [];
  const add = (part: string, name: string, values: Record<string, string | number | null | undefined>) => Object.entries(values).forEach(([measure, value]) => value !== null && value !== undefined && value !== '' && out.push({ part, name, measure, value }));
  add('Stock value', 'Today', { 'Value (₹)': r.value.now, Items: r.value.items });
  r.months.forEach((m) => add('Month by month', m.text, { 'Bought (₹)': m.bought, 'Given out (₹)': m.given, 'Worth at its end (₹)': m.worth }));
  r.value.byKind.forEach((x) => add('What the stock is', x.name, { 'Value (₹)': x.value }));
  r.value.byStore.forEach((x) => add('Where it lies', x.name, { 'Value (₹)': x.value }));
  r.value.byDepartment.forEach((x) => add('Who it was given to', x.name, { 'Value (₹)': x.value }));
  r.out.items.forEach((x) => add('Items that ran out', x.name, { 'Days with none': x.days, 'None to give today': x.outNow ? 'Yes' : 'No' }));
  r.slow.items.forEach((x) => add('Items that do not move', x.name, { 'Value (₹)': x.value, [`Held (${x.unit})`]: x.held, 'Last given': x.lastGiven }));
  r.requests.departments.forEach((x) => add('Requests', x.name, { Asked: x.asked, Given: x.given, Waiting: x.waiting, Late: x.late, 'Met in time (%)': x.percent }));
  r.buying.routes.forEach((x) => add('How it was bought', x.name, { Orders: x.orders, 'Value (₹)': x.value }));
  add('How it was bought', 'All', { 'Share through GeM (%)': r.buying.gemPercent, 'Deliveries inspected': r.buying.deliveries, 'Came on time (%)': r.buying.onTimePercent, 'Penalty (₹)': r.buying.penalty });
  r.fuel.vehicles.forEach((v) => add('Fuel', `${v.name}, ${v.regNo}`, { Litres: v.litres, 'Cost (₹)': v.amount, [v.meter === 'KM' ? 'Kilometres a litre' : 'Litres an hour']: v.perLitre, 'More than normal (%)': v.offPercent }));
  r.checks.stores.forEach((s) => add('Checks', s.name, { 'Last yearly check': s.yearlyOn, 'Items to be counted': s.due }));
  add('Checks', 'All', { 'Lines counted': r.checks.lines, 'Agreed with the books (%)': r.checks.agreePercent, 'Difference (₹)': r.checks.difference });
  r.disposal.ways.forEach((w) => add('Disposal', w.name, { Number: w.count, 'Brought (₹)': w.earned, 'Worth in the books (₹)': w.worth }));
  return out;
}
