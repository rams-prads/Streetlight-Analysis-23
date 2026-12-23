import { ConnectionDetail, WaterAccess, WaterApplication } from '../../../../core/models/water.model';
import { plural } from '../../../../shared/format/pj-format';
import { Ask, AskField, AskOption } from '../../../../shared/register';
import { todayIso } from '../../water-utils';

/** Every kind of application, asked in one short form each (SRS WTR-FR-003, 006, 008 and 009). */

export interface ChangeKind { kind: string; text: string; help: string; icon: string }
type Extra = { mobile?: string; te?: boolean; channel?: string };

const pipes = (a: WaterAccess, not?: number): AskOption[] => (a.pipeSizes?.length ? a.pipeSizes : [15, 20, 25, 40, 50]).filter((p) => p !== not).map((p) => ({ value: String(p), text: `${p} mm` }));
const uses = (a: WaterAccess, not?: string): AskOption[] => a.categories.filter((c) => c.code !== not).map((c) => ({ value: c.code, text: c.nameEn }));
const wards = (a: WaterAccess): AskOption[] => a.wards.map((w) => ({ value: w.wardId, text: `${w.wardNumber} · ${w.wardName}` }));
const METER: AskField = { key: 'isMetered', label: 'Meter', kind: 'choice', value: 'YES', options: [{ value: 'YES', text: 'With a meter' }, { value: 'NO', text: 'Without a meter' }] };
const PAPERS: AskField = { key: 'documents', label: 'Documents', kind: 'files', optional: true };
const why = (optional = true): AskField => ({ key: 'reason', label: 'Reason', kind: 'long', min: 5, optional });
const who: AskField[] = [{ key: 'applicantName', label: 'Name', kind: 'text', min: 3 }, { key: 'mobileNumber', label: 'Mobile', kind: 'mobile' }];
const consent = (te = false, own = false): AskField => ({ key: 'consent', kind: 'tick', label: te ? 'ఈ వివరాలను ఈ దరఖాస్తుకు ఉపయోగించడానికి అంగీకారం ఉంది' : own ? 'I agree to these details being used for this application' : 'The applicant agrees to these details being used for this application',
  missing: te ? 'అంగీకారం నమోదు చేయండి' : own ? 'Tick the box to agree' : 'Record that the applicant agrees' });

function send(v: Record<string, any>, more: Record<string, any>): Record<string, any> {
  const out: Record<string, any> = { channel: 'COUNTER', ...v, ...more };
  if (out['pipeSizeMm']) out['pipeSizeMm'] = Number(out['pipeSizeMm']);
  if (typeof out['isMetered'] === 'string') out['isMetered'] = out['isMetered'] === 'YES';
  out['documents'] = out['documents'] || [];
  return out;
}

const filed = (r: WaterApplication) => `Application ${r.applicationNo} is filed. Follow it under Applications.`;

export function temporaryAsk(a: WaterAccess): Ask {
  return {
    heading: 'Temporary connection', saveText: 'File it', path: '/applications', done: filed, rules: (v) => [[!!v['validFrom'] && !!v['validTo'] && v['validTo'] <= v['validFrom'], 'validTo', 'Choose a day after it starts']],
    intro: `For building work or an event${a.temporaryMaxDays ? `, for up to ${plural(a.temporaryMaxDays, 'day')}` : ''}. The deposit is returned after the final bill.`,
    fields: [{ key: 'purpose', label: 'What it is for', kind: 'choice', value: 'CONSTRUCTION', options: [{ value: 'CONSTRUCTION', text: 'Building work' }, { value: 'EVENT', text: 'An event' }] },
      { key: 'permitNo', label: 'Building permission number', kind: 'text', when: (v) => v['purpose'] !== 'EVENT' }, { key: 'eventNo', label: 'Number of the permission for the event', kind: 'text', when: (v) => v['purpose'] === 'EVENT' }, ...who,
      { key: 'wardId', label: 'Ward', kind: 'select', options: wards(a) }, { key: 'pipeSizeMm', label: 'Pipe size', kind: 'select', value: '15', options: pipes(a) }, { key: 'address', label: 'Address', kind: 'long', min: 5 },
      { key: 'validFrom', label: 'Day it starts', kind: 'date', min: todayIso() }, { key: 'validTo', label: 'Last day', kind: 'date', min: todayIso() }, METER, PAPERS, consent()],
    body: ({ eventNo, ...v }) => send(v, { appType: 'TEMP_CONNECTION', permitNo: eventNo || v['permitNo'] }),
  };
}

/** A house with its own water that joins the city's sewer. */
export function sewerOnlyAsk(a: WaterAccess): Ask {
  return {
    heading: 'Sewer connection without water', saveText: 'File it', path: '/applications', done: filed, intro: 'For a property with its own water, such as a borewell. A house on the city’s water applies from its own connection.',
    fields: [...who, { key: 'wardId', label: 'Ward', kind: 'select', options: wards(a) }, { key: 'categoryCode', label: 'Use of the property', kind: 'select', options: uses(a) }, { key: 'address', label: 'Address', kind: 'long', min: 5 },
      { key: 'upin', label: 'Property number', kind: 'text', optional: true }, { key: 'plotAreaSqm', label: 'Plot area (sq m)', kind: 'number', min: 1, optional: true, hint: 'Measured at the visit when left empty' }, PAPERS, consent()],
    body: (v) => send(v, { appType: 'SEWER_CONNECTION' }),
  };
}

/** What can be asked for on this connection as it stands. */
export function changeKinds(c: Pick<ConnectionDetail, 'status' | 'isMetered' | 'service'>): ChangeKind[] {
  const s = c.service;
  const on = c.status === 'ACTIVE';
  const own = s?.sewer?.kind !== 'SEWER_ONLY' && s?.relatedTo?.kind !== 'UNIT';
  const out: [boolean, ChangeKind][] = [
    [on && own && s?.sewer?.state !== 'CONNECTED', { kind: 'SEWER_CONNECTION', text: 'Join the sewer', help: 'Its charge, and the development charge once', icon: 'ri-drop-line' }],
    [on, { kind: 'OWNER_CHANGE', text: 'Change the owner', help: 'With the sale deed or mutation order', icon: 'ri-user-shared-line' }],
    [on && own, { kind: 'CATEGORY_CHANGE', text: 'Change the use', help: 'New rates start with the next bill period', icon: 'ri-store-2-line' }],
    [on && own, { kind: 'PIPE_SIZE_CHANGE', text: 'Change the pipe size', help: 'The new size is charged for', icon: 'ri-ruler-line' }],
    [on && own, { kind: 'METER_CONVERSION', text: c.isMetered ? 'Take the meter out' : 'Put in a meter', help: c.isMetered ? 'Billed at the flat rate afterwards' : 'Billed by what is used afterwards', icon: 'ri-dashboard-3-line' }],
    [on && own, { kind: 'SHIFTING', text: 'Move the connection', help: 'To another point or address', icon: 'ri-map-pin-line' }],
    [on && own, { kind: 'PART_CONNECTION', text: 'Connection for a part', help: 'A shop in a house, for example, at its own rate', icon: 'ri-layout-column-line' }],
    [on && own, { kind: 'ADDITIONAL_CONNECTION', text: 'Another connection', help: 'A second one on the same property', icon: 'ri-add-circle-line' }],
    [on, { kind: 'TEMP_DISCONNECTION', text: 'Disconnect for a while', help: 'When the house is empty', icon: 'ri-pause-circle-line' }],
    [c.status === 'TEMP_DISCONNECTED', { kind: 'TEMP_RECONNECTION', text: 'Reconnect', help: 'After a break that was asked for', icon: 'ri-play-circle-line' }],
    [on || c.status === 'TEMP_DISCONNECTED', { kind: 'PERM_DISCONNECTION', text: 'Close the connection', help: 'After a last bill; it cannot be opened again', icon: 'ri-close-circle-line' }],
  ];
  return out.filter(([ok]) => ok).map(([, k]) => k);
}

export function changeAsk(kind: string, c: ConnectionDetail, a: WaterAccess, x: Extra = {}): Ask {
  const te = !!x.te;
  const words = changeKinds(c).find((k) => k.kind === kind);
  const fields: Record<string, AskField[]> = {
    SEWER_CONNECTION: [{ key: 'plotAreaSqm', label: te ? 'స్థలం వైశాల్యం (చ.మీ)' : 'Plot area (sq m)', kind: 'number', min: 1, optional: true, hint: te ? 'ఖాళీగా ఉంచితే సిబ్బంది కొలుస్తారు' : 'Measured at the visit when left empty', value: c.service?.sewer?.plotAreaSqm ?? '' }, ...(te ? [] : [PAPERS])],
    OWNER_CHANGE: [{ ...who[0], label: 'New owner’s name' }, { ...who[1], label: 'New owner’s mobile' }, { ...PAPERS, label: 'Ownership papers', optional: false, hint: 'Sale deed, mutation order or similar' }, why()],
    CATEGORY_CHANGE: [{ key: 'categoryCode', label: 'New use', kind: 'select', options: uses(a, c.categoryCode) }, why(), PAPERS],
    PIPE_SIZE_CHANGE: [{ key: 'pipeSizeMm', label: 'New pipe size', kind: 'select', options: pipes(a, c.pipeSizeMm), hint: `Now ${c.pipeSizeMm} mm` }, why()],
    METER_CONVERSION: [why()],
    SHIFTING: [{ key: 'address', label: 'Address it moves to', kind: 'long', min: 5 }, { key: 'doorNo', label: 'Door number', kind: 'text', optional: true }, { key: 'wardId', label: 'Ward', kind: 'select', value: c.wardId, options: wards(a) }, why(), PAPERS],
    PART_CONNECTION: [{ key: 'label', label: 'Name of the part', kind: 'text', hint: 'For example: ground floor shop' }, { key: 'categoryCode', label: 'Use of the part', kind: 'select', options: uses(a, c.categoryCode) }, { key: 'areaSqft', label: 'Area of the part (sq ft)', kind: 'number', min: 1 },
      { key: 'pipeSizeMm', label: 'Pipe size', kind: 'select', value: '15', options: pipes(a) }, { key: 'segmentNo', label: 'Its part number in Property Tax', kind: 'text', optional: true }, METER, why(), PAPERS],
    ADDITIONAL_CONNECTION: [{ key: 'pipeSizeMm', label: 'Pipe size', kind: 'select', value: '15', options: pipes(a) }, { key: 'categoryCode', label: 'Use', kind: 'select', value: c.categoryCode, options: uses(a) }, METER, why(false), PAPERS],
    TEMP_DISCONNECTION: [why(false)], TEMP_RECONNECTION: [why()], PERM_DISCONNECTION: [why(false), PAPERS],
  };
  return {
    heading: te && kind === 'SEWER_CONNECTION' ? 'మురుగు కాలువకు కలపండి' : words?.text || 'Request', intro: te ? undefined : words?.help && `${words.help}. ${c.consumerNo}, ${c.consumerName}.`, saveText: te ? 'దరఖాస్తు పంపండి' : x.channel ? 'Send it' : 'File it', path: '/applications', te,
    fields: [...(fields[kind] || [why(false)]), consent(te, !!x.channel)],
    body: (v) => send(v, { appType: kind, consumerNo: c.consumerNo, ...(x.channel ? { channel: x.channel } : {}), ...(kind === 'METER_CONVERSION' ? { isMetered: !c.isMetered } : {}) }),
    done: (r) => (te ? `దరఖాస్తు ${r.applicationNo} అందింది.` : x.channel ? `Your application ${r.applicationNo} is received. You get an SMS at each step.` : filed(r)),
  };
}
