import { Ask } from '../../shared/register';
import {
  TrlEnterpriseRow, TrlOptions, TrlPlaceInfo, TrlSocialAudit, TrlTvcMakeup, TrlTvcMeeting, TrlTvcMember, TrlVendCharter, TrlVendor, TrlZone,
} from '../../core/models/trl.model';
import { dateText, plural } from '../../shared/format/pj-format';
import { floorText } from './shared/trl-spot.component';
import { rupees } from './shared/trl-total.component';

/** Every step an officer takes on a licence's place, an enterprise's number, the city's options and street vending, as a form: what is asked and where it goes. */

const url = encodeURIComponent;
const yesNo = [{ value: 'yes', text: 'Yes' }, { value: 'no', text: 'No' }];

/** The day n days from today, as yyyy-mm-dd in the person's own time. */
export function dayFrom(n: number, from = new Date()): string {
  return new Date(from.getFullYear(), from.getMonth(), from.getDate() + n).toLocaleDateString('en-CA');
}

/** Money taken at the licensing counter. The key is made once, so pressing twice takes it once. */
export function counterAsk(heading: string, path: string, amount: number, intro: string): Ask {
  const idempotencyKey = crypto.randomUUID().replace(/-/g, '');
  return {
    heading, path, intro, saveText: `Take ${rupees(amount)}`,
    fields: [{ key: 'mode', label: 'How it is paid', kind: 'choice', value: 'CASH', options: [{ value: 'CASH', text: 'Cash', help: 'Goes into your day-end close' }, { value: 'UPI', text: 'UPI' }, { value: 'CARD', text: 'Card' }] }],
    body: (v) => ({ ...v, idempotencyKey }),
  };
}

// ---- the licence's place in its building ------------------------------------------------------------------------------------------

export function placeAsk(licenceNo: string, p: TrlPlaceInfo): Ask {
  const roof = (kind: string) => !!p.kinds.find((k) => k.code === kind)?.roof;
  return {
    heading: 'Where in the building it is', path: `/establishments/${url(licenceNo)}/place`, saveText: 'Save the place', intro: 'Property Tax is told at once, so the floor is taxed as a shop, or the roof as a tower or a hoarding.',
    fields: [
      { key: 'kind', label: 'What is there', kind: 'select', value: p.spot?.kind ?? 'WHOLE', options: [{ value: 'WHOLE', text: 'A shop or office' }, ...p.kinds.map((k) => ({ value: k.code, text: k.name }))] },
      { key: 'floorNo', label: 'Floor', kind: 'select', value: p.spot?.floorNo != null ? String(p.spot.floorNo) : '', optional: true, none: 'The whole building', options: p.floors.map((f) => ({ value: String(f), text: floorText(f) })), when: (v) => !roof(v['kind']) },
    ],
    rules: (v) => [[v['kind'] !== 'WHOLE' && !roof(v['kind']) && !v['floorNo'], 'floorNo', 'Choose the floor']],
    body: (v) => ({ kind: v['kind'], onRoof: roof(v['kind']), floorNo: v['floorNo'] == null ? null : Number(v['floorNo']) }),
  };
}

// ---- enterprises ------------------------------------------------------------------------------------------------------------------

export function numberAsk(e: TrlEnterpriseRow, found: boolean): Ask {
  return {
    heading: found ? 'The number is in the register' : 'The number is not in the register', path: `/enterprises/${url(e.id)}/check`, saveText: found ? 'Record that it was found' : 'Record that it was not found', danger: !found,
    intro: found ? `You looked up ${e.number} on the ${e.register} website and it names ${e.name}.`
      : `You looked up ${e.number} on the ${e.register} website and it is not there, or names someone else. What the number earned is taken back, and the shop is put down for a visit.`,
    fields: [{ key: 'note', label: 'Note', kind: 'long', max: 500, optional: found, min: found ? undefined : 5 }], body: (v) => ({ found, note: v['note'] }),
  };
}

// ---- the city's options -----------------------------------------------------------------------------------------------------------

export function optionsAsk(o: TrlOptions): Ask {
  const days = [...new Set([90, 60, 45, 30, 15, 7, 3, 1, ...o.remindDays])].sort((a, b) => b - a);
  return {
    heading: 'Change renewals and GST', path: '/options', saveText: 'Save the change', intro: 'The change starts on the day you choose. Licences already renewed keep what they were charged.',
    fields: [
      { key: 'effectiveFrom', label: 'Starts on', kind: 'date', value: dayFrom(0), min: dayFrom(0), missing: 'Choose today or a later day' },
      { key: 'autoRenewal', label: 'Let low-risk licences renew by themselves', kind: 'choice', value: o.autoRenewal ? 'yes' : 'no', options: yesNo },
      { key: 'autoPayDays', label: 'Days to pay after a licence renews by itself', kind: 'number', value: o.autoPayDays, min: 1, max: 90, when: (v) => v['autoRenewal'] === 'yes' },
      { key: 'maxYears', label: 'Most years a low-risk trade may pay for together', kind: 'select', value: String(o.maxYears), options: [1, 2, 3, 4, 5].map((n) => ({ value: String(n), text: plural(n, 'year') })) },
      { key: 'remindDays', label: 'Reminders before a licence ends', kind: 'many', value: o.remindDays.map(String), options: days.map((d) => ({ value: String(d), text: `${plural(d, 'day')} before` })), missing: 'Choose when to remind' },
      ...o.gst.map((g) => ({ key: `gst_${g.code}`, label: `GST on: ${g.name.charAt(0).toLowerCase()}${g.name.slice(1)}, in percent`, kind: 'number' as const, value: g.percent, min: 0, max: 28 })),
      { key: 'vendingFee', label: 'Fee to renew a certificate of vending', kind: 'money', value: o.vendingFee, min: 0, max: 100000 },
      { key: 'reason', label: 'Council resolution or reason', kind: 'long', min: 5, max: 500 },
    ],
    rules: (v) => [[v['remindDays'].length > 5, 'remindDays', 'Choose five reminders or fewer']],
    body: (v) => ({
      effectiveFrom: v['effectiveFrom'], autoRenewal: v['autoRenewal'] === 'yes', autoPayDays: v['autoPayDays'] ?? o.autoPayDays, maxYears: Number(v['maxYears']), remindDays: v['remindDays'].map(Number),
      gst: Object.fromEntries(o.gst.map((g) => [g.code, v[`gst_${g.code}`]])), vendingFee: v['vendingFee'], reason: v['reason'],
    }),
  };
}

// ---- street vendors ---------------------------------------------------------------------------------------------------------------

const relations = [{ value: 'SPOUSE', text: 'Husband or wife' }, { value: 'CHILD', text: 'Son or daughter' }];

export function surveyAsk(zones: TrlZone[]): Ask {
  const named = (v: Record<string, any>) => !!String(v['nomineeName'] ?? '').trim();
  return {
    heading: 'Count a vendor', path: '/vending/survey', saveText: 'Count the vendor', uploadTo: '/vending/photos', intro: 'Stand beside the vendor. The photo and the place show that the vendor was seen there.',
    fields: [
      { key: 'proof', label: 'Photo of the vendor', kind: 'proof' },
      { key: 'name', label: 'Vendor’s name', kind: 'text', min: 3, max: 150 }, { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true }, { key: 'goods', label: 'What they sell', kind: 'text', min: 2, max: 120 },
      { key: 'kind', label: 'How they vend', kind: 'choice', value: 'STATIONARY', options: [{ value: 'STATIONARY', text: 'From a fixed place' }, { value: 'MOBILE', text: 'Moving' }, { value: 'TIME_SHARED', text: 'From a place shared by the hour' }] },
      { key: 'place', label: 'Where they stand', kind: 'text', min: 3, max: 200, hint: 'Street and a landmark' }, { key: 'timing', label: 'Hours', kind: 'text', min: 3, max: 80, hint: 'Such as 6 am to 11 am' },
      { key: 'sinceYear', label: 'Vending here since', kind: 'number', optional: true, min: 1940, max: new Date().getFullYear(), hint: 'The year' },
      { key: 'zone', label: 'Zone', kind: 'select', optional: true, none: 'The zone they stand in', options: zones.filter((z) => z.kind !== 'NONE').map((z) => ({ value: z.code, text: z.name })) },
      { key: 'isWoman', label: 'The vendor is a woman', kind: 'tick', optional: true }, { key: 'hasDisability', label: 'The vendor has a disability', kind: 'tick', optional: true },
      { key: 'social', label: 'Group', kind: 'select', value: 'GENERAL', options: [{ value: 'GENERAL', text: 'General' }, { value: 'SC', text: 'Scheduled Caste' }, { value: 'ST', text: 'Scheduled Tribe' }, { value: 'OBC', text: 'Other Backward Class' }, { value: 'MINORITY', text: 'Minority' }] },
      { key: 'nomineeName', label: 'Who carries on if the vendor cannot', kind: 'text', optional: true, max: 150, hint: 'The vendor’s husband, wife, son or daughter' },
      { key: 'nomineeRelation', label: 'They are the vendor’s', kind: 'select', options: relations, when: named }, { key: 'nomineeMobile', label: 'Their mobile', kind: 'mobile', optional: true, when: named },
    ],
    body: ({ nomineeName, nomineeRelation, nomineeMobile, ...v }) => ({ ...v, nominee: nomineeName ? { name: nomineeName, relation: nomineeRelation, mobile: nomineeMobile ?? null } : null }),
  };
}

export function nomineeAsk(v: TrlVendor): Ask {
  return {
    heading: 'Nominee', method: 'put', path: `/vending/vendors/${url(v.covNo || v.surveyNo)}/nominee`, saveText: 'Save the nominee', intro: 'The certificate can pass to this person if the vendor dies or can no longer work.',
    fields: [{ key: 'name', label: 'Name', kind: 'text', min: 3, max: 150, value: v.nominee?.name }, { key: 'relation', label: 'The vendor’s', kind: 'select', value: v.nominee?.relation, options: relations }, { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true, hint: v.nominee?.hasMobile ? 'Type it again to keep it' : '' }],
  };
}

export function passOnAsk(v: TrlVendor): Ask {
  return {
    heading: `Pass the certificate to ${v.nominee!.name}`, path: `/vending/vendors/${url(v.covNo || v.surveyNo)}/pass-on`, saveText: 'Pass it on', danger: true, intro: `${v.nominee!.name} takes the place of ${v.name}, with the same spot, number and last day. This cannot be undone.`,
    fields: [{ key: 'reason', label: 'Why', kind: 'choice', options: [{ value: 'DEATH', text: 'The vendor has died' }, { value: 'DISABILITY', text: 'The vendor can no longer work' }] }, { key: 'note', label: 'Paper you saw', kind: 'text', min: 5, max: 500, hint: 'Such as the death certificate and its number' }],
  };
}

// ---- the Town Vending Committee ---------------------------------------------------------------------------------------------------

export function memberAsk(): Ask {
  return {
    heading: 'Add a member', path: '/vending/members', saveText: 'Add the member',
    fields: [{ key: 'name', label: 'Name', kind: 'text', min: 3, max: 150 }, { key: 'role', label: 'Sits as', kind: 'select', options: Object.entries(ROLE).map(([value, text]) => ({ value, text })) },
      { key: 'isWoman', label: 'The member is a woman', kind: 'tick', optional: true }, { key: 'termTo', label: 'Term ends', kind: 'date', optional: true, min: dayFrom(0) }],
  };
}

export const ROLE: Record<TrlTvcMember['role'], string> = { CHAIR: 'Chair', OFFICIAL: 'Official', VENDOR: 'Elected by vendors', CIVIL: 'NGO, bank or residents’ body' };

export function endMemberAsk(m: TrlTvcMember): Ask {
  return { heading: `End the term of ${m.name}`, path: `/vending/members/${url(m.id)}/end`, saveText: 'End the term', danger: true, intro: 'Past meetings still name them.', fields: [] };
}

export function meetingAsk(): Ask {
  return {
    heading: 'Plan a meeting', path: '/vending/meetings', saveText: 'Plan the meeting',
    fields: [{ key: 'onDate', label: 'Day', kind: 'date', min: dayFrom(0), missing: 'Choose today or a later day' }, { key: 'place', label: 'Place', kind: 'text', min: 3, max: 200 },
      { key: 'agenda', label: 'What it is about', kind: 'rows', one: 'subject', cells: [{ key: 'text', label: 'Subject', kind: 'text' }] }],
    body: (v) => ({ ...v, agenda: v['agenda'].map((a: { text: string }) => a.text) }),
  };
}

export function heldAsk(m: TrlTvcMeeting, members: TrlTvcMember[], makeup: TrlTvcMakeup, zones: TrlZone[]): Ask {
  return {
    heading: `Record meeting ${m.meetingNo}`, path: `/vending/meetings/${url(m.meetingNo)}/held`, saveText: 'Record the meeting', intro: `At least ${makeup.quorum} of the ${makeup.members} members must be there to decide anything.`,
    fields: [
      { key: 'present', label: 'Who came', kind: 'many', options: members.map((x) => ({ value: x.id, text: `${x.name}, ${ROLE[x.role].toLowerCase()}` })) }, { key: 'minutes', label: 'Minutes', kind: 'long', min: 10, max: 5000 },
      { key: 'decisions', label: 'Decisions', kind: 'rows', one: 'decision', optional: true, cells: [{ key: 'text', label: 'What was decided', kind: 'text' }, { key: 'reason', label: 'Why', kind: 'text' },
        { key: 'zone', label: 'Zone, if it is about one', kind: 'select', optional: true, options: zones.map((z) => ({ value: z.code, text: z.name })) }] },
    ],
    rules: (v) => [
      [!!v['decisions'].length && v['present'].length < makeup.quorum, 'decisions', `Only ${v['present'].length} came. Decisions need ${makeup.quorum}`],
      [v['decisions'].some((d: any) => [d.text, d.reason].some((t) => String(t).trim().length < 10)), 'decisions', 'Write each decision and its reason in 10 letters or more'],
    ],
  };
}

export function charterAsk(c: TrlVendCharter | null): Ask {
  return {
    heading: c ? 'Change the charter' : 'Write the charter', path: '/vending/charter', saveText: 'Publish it', intro: 'What the city promises street vendors, and in how many days. Anyone can read it without signing in.',
    fields: [{ key: 'items', label: 'Promises', kind: 'rows', one: 'promise', value: c?.items.map((i) => ({ promise: i.promise, days: i.days ?? '' })), cells: [{ key: 'promise', label: 'What the city does', kind: 'text' }, { key: 'days', label: 'Within how many days', kind: 'number', optional: true, min: 0, max: 365 }] }],
  };
}

export function auditAsk(): Ask {
  return {
    heading: 'Record a social audit', path: '/vending/social-audits', saveText: 'Record the audit',
    fields: [{ key: 'onDate', label: 'Day', kind: 'date', max: dayFrom(0), value: dayFrom(0) }, { key: 'auditor', label: 'Who held it', kind: 'text', min: 3, max: 200 }, { key: 'vendorsHeard', label: 'Vendors heard', kind: 'number', min: 0, max: 100000 },
      { key: 'findings', label: 'What was found', kind: 'rows', one: 'finding', optional: true, cells: [{ key: 'text', label: 'Finding', kind: 'text' }] }],
    body: (v) => ({ ...v, findings: v['findings'].map((f: { text: string }) => f.text) }),
  };
}

export function findingAsk(a: TrlSocialAudit): Ask {
  const open = a.findings.map((f, i) => ({ value: String(i), text: f.text, done: !!f.doneOn })).filter((f) => !f.done);
  return {
    heading: 'Record what was done', path: (v) => `/vending/social-audits/${url(a.auditNo)}/findings/${v['index']}/done`, saveText: 'Save', intro: `Social audit of ${dateText(a.on)}, held by ${a.auditor}.`,
    fields: [{ key: 'index', label: 'About', kind: 'choice', value: open.length === 1 ? open[0].value : '', options: open }, { key: 'action', label: 'What was done', kind: 'long', min: 5, max: 500 }], body: (v) => ({ action: v['action'] }),
  };
}
