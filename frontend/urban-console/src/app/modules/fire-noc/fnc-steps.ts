import { map } from 'rxjs';
import { FncService } from '../../core/services/fnc.service';
import { dateText, plural } from '../../shared/format/pj-format';
import { Ask, AskOption } from '../../shared/register';
import type { FncInspection } from './dialogs/fnc-inspect.component';
import { FncAudit, FncAuditor, FncBuildingRow, FncCase, FncFinding, FncFire, FncHydrant, FncStation, FncTrade, FncVisit, FncVisitRow, farText } from './fnc-safety';
import { FncApplication, FncSetup, rupees } from './fnc-utils';

/** Every step taken on a building, a visit, an audit or a notice, as a form: what is asked and where it goes. */

const url = encodeURIComponent;
const buildingFiles = (no: string) => `/buildings/${url(no)}`;
/** The day n days from today, as yyyy-mm-dd in the person's own time. */
export function dayAfter(n: number, from = new Date()): string {
  return new Date(from.getFullYear(), from.getMonth(), from.getDate() + n).toLocaleDateString('en-CA');
}
const first = (refs: string[] | null | undefined) => refs?.[0] || null;
const point = (g: any): { lat: number | null; lng: number | null } => ({ lat: g?.coordinates?.[1] ?? null, lng: g?.coordinates?.[0] ?? null });
const opts = (list: { code: string; en: string }[] | undefined): AskOption[] => (list || []).map((x) => ({ value: x.code, text: x.en }));

// ---- the owner's steps ------------------------------------------------------------------------------------------------------------

export function fixedAsk(f: FncFinding): Ask {
  return {
    heading: 'Say it is put right', path: `/findings/${url(f.id)}/fixed`, saveText: 'Send', uploadTo: f.buildingNo ? buildingFiles(f.buildingNo) : f.appNo || '',
    intro: `${f.en}. The fire cell looks at it again before it is closed.`,
    fields: [{ key: 'note', label: 'What was done', kind: 'long', min: 3 }, { key: 'papers', label: 'Photos or bills that show it', kind: 'files' }],
    done: () => 'Sent. The fire cell checks it on the next visit.',
  };
}

export function renewAsk(a: { appNo: string; name: string; validUntil: string | null; occupants?: number | null; hazardous?: string | null }): Ask {
  return {
    heading: `Renew the Fire NOC of ${a.name}`, path: `/applications/${url(a.appNo)}/renew`, saveText: 'Ask for the renewal', uploadTo: a.appNo,
    intro: a.validUntil ? `The NOC you have ${new Date(a.validUntil) < new Date() ? 'ended' : 'runs until'} ${dateText(a.validUntil)}. A renewal asked for in time starts the day after it ends, so no day is lost.` : undefined,
    fields: [
      { key: 'contractor', label: 'Firm that maintains the fire systems', kind: 'text', min: 3 }, { key: 'contractNo', label: 'Contract number', kind: 'text' },
      { key: 'contractTo', label: 'Contract runs until', kind: 'date', min: dayAfter(0), missing: 'Choose the last day of a contract that is still running' },
      { key: 'testedOn', label: 'Fire systems last tested on', kind: 'date', min: dayAfter(-366), max: dayAfter(0), missing: 'Choose a day in the last 12 months' },
      { key: 'papers', label: 'Maintenance contract and test records', kind: 'files', hint: 'Photos or PDF files' },
      { key: 'occupants', label: 'Most people inside at once', kind: 'number', min: 0, max: 200000, value: a.occupants ?? '' }, { key: 'hazardousStorage', label: 'Hazardous material stored', kind: 'text', optional: true, value: a.hazardous || '' },
      { key: 'unchanged', label: 'No floor, use or fire system has changed since the last NOC', kind: 'tick', hint: 'If something changed, apply for a new NOC instead' },
    ],
    // an empty box means nothing is stored any more; leaving it out would keep what was there
    body: (v) => ({ ...v, hazardousStorage: v['hazardousStorage'] || '' }),
    done: (x: FncApplication) => `Renewal ${x.appNo} is in. Pay ${rupees(x.fee)} and the fire cell takes it up.`,
  };
}

export function answerAsk(a: Pick<FncApplication, 'appNo' | 'queries'>): Ask {
  const q = a.queries?.find((x) => !x.answeredAt);
  return {
    heading: 'Answer the fire cell', intro: q ? `They asked: ${q.question}` : undefined, path: `/applications/${url(a.appNo)}/queries/answer`, saveText: 'Send the answer', uploadTo: a.appNo,
    fields: [{ key: 'answer', label: 'Your answer', kind: 'long', min: 3 }, { key: 'papers', label: 'Papers or photos', kind: 'files', optional: true }], done: () => 'Your answer is with the fire cell.',
  };
}

export function noticeAnswerAsk(c: FncCase): Ask {
  const n = c.notices[c.notices.length - 1];
  return {
    heading: `Answer the ${n.en.toLowerCase()}`, intro: `${n.text} It runs until ${dateText(n.until)}.`, path: `/cases/${url(c.caseNo)}/answer`, saveText: 'Send the answer', uploadTo: buildingFiles(c.buildingNo),
    fields: [{ key: 'answer', label: 'Your answer', kind: 'long', min: 10 }, { key: 'papers', label: 'Papers or photos', kind: 'files', optional: true }], done: () => 'Your answer is with the fire cell.',
  };
}

// ---- visits -----------------------------------------------------------------------------------------------------------------------

export function questionAsk(a: Pick<FncApplication, 'appNo' | 'applicantName'>): Ask {
  return {
    heading: 'Ask the applicant', path: `/applications/${url(a.appNo)}/queries`, saveText: 'Send the question', intro: 'The time to decide stops until they answer.',
    fields: [{ key: 'question', label: `What ${a.applicantName} has to explain or send`, kind: 'long', min: 10 }], done: () => 'The question is with the applicant.',
  };
}

export function planVisitAsk(b: Pick<FncBuildingRow, 'buildingNo' | 'name'>): Ask {
  return {
    heading: `Plan a visit to ${b.name}`, path: `/buildings/${url(b.buildingNo)}/visits`, saveText: 'Put it on the list',
    fields: [{ key: 'dueOn', label: 'To be made by', kind: 'date', min: dayAfter(0), value: dayAfter(7), missing: 'Choose today or a later day' }, { key: 'why', label: 'Why', kind: 'text', min: 5, hint: 'The inspector reads this' }],
    done: (_, v) => `The visit is on the list, due ${dateText(v['dueOn'])}.`,
  };
}

export function decideVisitAsk(v: Pick<FncVisit, 'visitNo' | 'missing'>, accept: boolean): Ask {
  return accept
    ? { heading: 'Accept this inspection', path: `/visits/${url(v.visitNo)}/decide`, saveText: 'Accept it', intro: v.missing ? `The owner is told to put right ${plural(v.missing, 'measure')}, with the last day, and the building’s rating follows.` : 'Every measure was in place. Older ones on record are closed.',
        fields: [{ key: 'note', label: 'Note', kind: 'long', optional: true }], body: (x) => ({ ...x, accept: true }), done: () => 'The inspection is accepted.' }
    : { heading: 'Send it back', path: `/visits/${url(v.visitNo)}/decide`, saveText: 'Send it back', fields: [{ key: 'note', label: 'What has to be looked at again', kind: 'long', min: 5 }], body: (x) => ({ ...x, accept: false }), done: () => 'The visit went back to the inspector.' };
}

export function cancelVisitAsk(v: Pick<FncVisit, 'visitNo'>): Ask {
  return { heading: 'Take this visit off the list', path: `/visits/${url(v.visitNo)}/cancel`, saveText: 'Take it off', danger: true, fields: [{ key: 'why', label: 'Why it is not needed', kind: 'text', min: 5 }], done: (x) => x.message };
}

// ---- audits -----------------------------------------------------------------------------------------------------------------------

export function auditAsk(b: Pick<FncBuildingRow, 'buildingNo' | 'name'>, fnc: FncService): Ask {
  return {
    heading: `Ask for an audit of ${b.name}`, path: `/buildings/${url(b.buildingNo)}/audits`, saveText: 'Ask for the audit', intro: 'The owner pays the auditor. The report comes back to the fire cell.',
    fields: [{ key: 'licenceNo', label: 'Auditor', kind: 'select', hint: 'Only those whose licence is in force', load: () => fnc.get<{ items: FncAuditor[] }>('/auditors', { limit: 100 }).pipe(map((p) => p.items.filter((a) => a.usable).map((a) => ({ value: a.licenceNo, text: a.name })))) },
      { key: 'dueOn', label: 'Report by', kind: 'date', min: dayAfter(1), value: dayAfter(21) }, { key: 'why', label: 'Anything to look at closely', kind: 'long', optional: true }],
    done: (x: FncAudit) => `${x.auditor} is asked, and reports by ${dateText(x.dueOn)}.`,
  };
}

export function auditReportAsk(a: FncAudit, setup: FncSetup | null, occupancy?: string): Ask {
  const items = [...(setup?.checklist || []), ...(setup?.checklistMore || []).filter((c) => !occupancy || c.occupancies.includes(occupancy))];
  return {
    heading: `Record the report of ${a.auditor}`, path: `/audits/${url(a.auditNo)}/report`, saveText: 'Save the report', uploadTo: buildingFiles(a.buildingNo),
    fields: [{ key: 'visitedOn', label: 'Day of the audit', kind: 'date', min: a.askedAt.slice(0, 10), max: dayAfter(0), missing: 'Choose a day from the one it was asked for to today' }, { key: 'summary', label: 'What the auditor says', kind: 'long', min: 10 },
      { key: 'missing', label: 'Measures not in place', kind: 'rows', one: 'measure', optional: true, hint: 'Leave empty if everything is in place', cells: [{ key: 'code', label: 'Measure', kind: 'select', options: opts(items) }, { key: 'note', label: 'What is wrong', kind: 'text', optional: true }] },
      { key: 'papers', label: 'The signed report', kind: 'files' }],
    done: () => 'The report is saved. Accept it, and the owner is told what to put right.',
  };
}

export function decideAuditAsk(a: FncAudit, accept: boolean): Ask {
  return accept
    ? { heading: `Accept the audit of ${a.name || a.auditNo}`, path: `/audits/${url(a.auditNo)}/decide`, saveText: 'Accept it', intro: a.found.length ? `The owner is told to put right ${plural(a.found.length, 'measure')}, with the last day.` : 'Nothing was found missing.',
        fields: [{ key: 'note', label: 'Note', kind: 'long', optional: true }], body: (x) => ({ ...x, accept: true }), done: () => 'The audit is accepted.' }
    : { heading: 'Send the report back', path: `/audits/${url(a.auditNo)}/decide`, saveText: 'Send it back', fields: [{ key: 'note', label: 'What the auditor has to correct', kind: 'long', min: 5 }], body: (x) => ({ ...x, accept: false }), done: () => 'The report went back to the auditor.' };
}

export function auditorAsk(a?: FncAuditor): Ask {
  return {
    heading: a ? `Change ${a.name}` : 'Add an auditor', path: '/auditors', saveText: 'Save',
    fields: [{ key: 'name', label: 'Firm', kind: 'text', min: 3, value: a?.name }, ...(a ? [] : [{ key: 'licenceNo', label: 'Licence number', kind: 'text' as const, min: 3 }]), { key: 'person', label: 'Person who signs', kind: 'text', min: 3, value: a?.person },
      { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true, value: a?.mobile || '' }, { key: 'validTo', label: 'Licence runs until', kind: 'date', value: a?.validTo }, { key: 'active', label: 'May be given audits', kind: 'tick', optional: true, value: a ? a.state === 'ACTIVE' : true },
      { key: 'note', label: 'Note', kind: 'long', optional: true, value: a?.note || '' }],
    body: (v) => ({ ...v, licenceNo: a ? a.licenceNo : v['licenceNo'] }), done: (x: FncAuditor) => `${x.name} is saved.`,
  };
}

// ---- action on an unsafe building ---------------------------------------------------------------------------------------------------

const GROUNDS: AskOption[] = [{ value: 'OVERDUE', text: 'Missing safety measures not put right in time' }, { value: 'NO_NOC', text: 'Used without a Fire NOC' }, { value: 'ENDED', text: 'Fire NOC ended and not renewed' }, { value: 'DANGER', text: 'Danger to life' }, { value: 'OTHER', text: 'Another breach of fire safety rules' }];

/** What the record already shows is chosen beforehand. */
export function groundOf(b: Pick<FncBuildingRow, 'lateFindings' | 'noc'>): string {
  return b.lateFindings ? 'OVERDUE' : b.noc === 'NONE' ? 'NO_NOC' : b.noc === 'ENDED' ? 'ENDED' : '';
}

export function caseAsk(b: FncBuildingRow): Ask {
  return {
    heading: `Start action on ${b.name}`, path: `/buildings/${url(b.buildingNo)}/cases`, saveText: 'Start', danger: true, intro: 'The law’s steps follow one after another: the first notice, the final notice, then an order to close. Each waits until the one before has run out.',
    fields: [{ key: 'ground', label: 'Why', kind: 'choice', options: GROUNDS, value: groundOf(b) }, { key: 'text', label: 'What is wrong', kind: 'long', min: 10 },
      { key: 'danger', label: 'People are in danger now', kind: 'tick', optional: true, hint: 'The Commissioner can then order it closed at once' }],
    done: (x: FncCase) => `Case ${x.caseNo} is open. Next: ${x.next.en.toLowerCase()}.`,
  };
}

export function noticeAsk(c: FncCase): Ask {
  return {
    heading: `Give the ${c.next.en.toLowerCase()}`, path: `/cases/${url(c.caseNo)}/notices`, saveText: 'Give the notice', uploadTo: buildingFiles(c.buildingNo), intro: `${c.next.says || ''} ${c.next.days ? `It runs for ${c.next.days} days from the day it is served.` : ''}`.trim(),
    fields: [{ key: 'text', label: 'What the owner has to do', kind: 'long', min: 10, value: c.text }, { key: 'servedHow', label: 'How it was served', kind: 'select', options: [{ value: 'HAND', text: 'Given by hand' }, { value: 'PASTED', text: 'Pasted on the building' }, { value: 'POST', text: 'Sent by registered post' }] },
      { key: 'servedOn', label: 'Served on', kind: 'date', value: dayAfter(0), min: dayAfter(-30), max: dayAfter(0), missing: 'Choose a day in the last month' }, { key: 'photo', label: 'Photo of it as served', kind: 'files', optional: true, accept: 'image/*' }],
    // a notice pasted on a wall needs the photo: it is the only proof
    rules: (v) => [[v['servedHow'] === 'PASTED' && !v['photo']?.length, 'photo', 'Add a photo of the notice on the building']],
    body: (v) => ({ ...v, photo: first(v['photo']) }), done: (x: FncCase) => { const n = x.notices[x.notices.length - 1]; return `${n.en} ${n.noticeNo} is given. It runs until ${dateText(n.until)}.`; },
  };
}

export function orderAsk(c: FncCase): Ask {
  return { heading: `Order ${c.name} closed and sealed`, path: `/cases/${url(c.caseNo)}/order`, saveText: 'Give the order', danger: true, intro: 'The Fire NOC is taken back, and the trade licence cannot be renewed. You can then show the building on the public list.',
    fields: [{ key: 'text', label: 'The order and its reasons', kind: 'long', min: 20 }], done: (x: FncCase) => `Order ${x.orderNo} is given.` };
}

export function sealAsk(c: FncCase): Ask {
  return {
    heading: `Seal ${c.name}`, path: `/cases/${url(c.caseNo)}/seal`, saveText: 'Record the sealing', danger: true, uploadTo: buildingFiles(c.buildingNo),
    fields: [{ key: 'photo', label: 'Photo of the seal', kind: 'files', accept: 'image/*' }, { key: 'spot', label: 'Where you are', kind: 'place', optional: c.latitude == null, near: c.latitude == null ? null : { lat: c.latitude, lng: c.longitude!, what: 'the building', withinM: 100 } }, { key: 'remark', label: 'Note', kind: 'long', optional: true }],
    body: (v) => ({ ...v, photo: first(v['photo']) }), done: () => 'The sealing is recorded.',
  };
}

export function cutAsk(c: FncCase, setup: FncSetup | null): Ask {
  const kinds = setup?.enforce?.cuts || [];
  return {
    heading: 'Power or water cut', path: `/cases/${url(c.caseNo)}/cuts`, saveText: 'Save', intro: 'Record the letter first. Add the day of the cut, and of its return, when you hear of it.',
    fields: [{ key: 'code', label: 'What', kind: 'select', options: kinds.map((k) => ({ value: k.code, text: `${k.en}: ${k.to.charAt(0).toLowerCase()}${k.to.slice(1)}` })) }, { key: 'letterNo', label: 'Letter number', kind: 'text', min: 2 },
      { key: 'sentOn', label: 'Letter sent on', kind: 'date', value: dayAfter(0), max: dayAfter(0) }, { key: 'doneOn', label: 'Cut on', kind: 'date', optional: true, max: dayAfter(0) }, { key: 'restoredOn', label: 'Given back on', kind: 'date', optional: true, max: dayAfter(0) }],
    done: () => 'Saved.',
  };
}

export function courtAsk(c: FncCase): Ask {
  const k = c.court;
  return { heading: 'Court case', path: `/cases/${url(c.caseNo)}/court`, saveText: 'Save',
    fields: [{ key: 'court', label: 'Court', kind: 'text', min: 3, value: k?.court }, { key: 'caseNo', label: 'Case number there', kind: 'text', value: k?.caseNo }, { key: 'filedOn', label: 'Filed on', kind: 'date', max: dayAfter(0), value: k?.filedOn }, { key: 'nextOn', label: 'Next hearing', kind: 'date', optional: true, value: k?.nextOn || '' },
      { key: 'outcome', label: 'What the court said', kind: 'long', optional: true, value: k?.outcome || '' }], done: () => 'The court case is saved.' };
}

export function publishAsk(c: FncCase): Ask {
  const on = !c.publicFrom;
  return { heading: on ? 'Show this building to the public' : 'Take this building off the public list', path: `/cases/${url(c.caseNo)}/publish`, saveText: on ? 'Show it' : 'Take it off', danger: on,
    intro: on ? 'Its name, address, use and the action taken appear on the open page. The owner’s name and mobile do not.' : 'It no longer appears on the open page.', fields: [], body: () => ({ on }), done: () => (on ? 'The building is on the public list.' : 'The building is off the public list.') };
}

export function closeCaseAsk(c: FncCase): Ask {
  return { heading: `Close the case on ${c.name}`, path: `/cases/${url(c.caseNo)}/close`, saveText: 'Close the case', intro: c.openFindings ? `${plural(c.openFindings, 'measure')} on record ${c.openFindings === 1 ? 'is' : 'are'} still not in place.` : c.state === 'SEALED' ? 'The seal comes off, and a Fire NOC that was taken back is in force again if its time has not run out.' : undefined,
    fields: [{ key: 'text', label: 'Why it can be closed', kind: 'long', min: 10 }], done: (x) => x.message };
}

// ---- fires ------------------------------------------------------------------------------------------------------------------------

export function fireAsk(setup: FncSetup | null, fnc: FncService, b?: Pick<FncBuildingRow, 'buildingNo' | 'name' | 'latitude'>): Ask {
  return {
    heading: b ? `Record a fire at ${b.name}` : 'Record a fire', path: '/fires', saveText: 'Save the fire', uploadTo: '/fires',
    intro: b ? undefined : 'Mark the place. If it is a building on the register, tie the fire to it afterwards, and a visit within 7 days is planned.',
    fields: [
      ...(b ? [] : [{ key: 'place', label: 'Place', kind: 'text' as const, min: 5, hint: 'Building, street and landmark' }, { key: 'wardNo', label: 'Ward', kind: 'number' as const, optional: true, min: 1, max: 999 }, { key: 'shape', label: 'Mark it on the map', kind: 'shape' as const, shape: 'point' as const }]),
      { key: 'at', label: 'Call came at', kind: 'moment' }, { key: 'reachedAt', label: 'Engine reached at', kind: 'moment', optional: true }, { key: 'outAt', label: 'Fire was out at', kind: 'moment', optional: true },
      { key: 'station', label: 'Fire station', kind: 'select', optional: true, none: 'Not known', load: () => fnc.get<{ items: FncStation[] }>('/stations', { limit: 100 }).pipe(map((p) => p.items.map((s) => ({ value: s.name, text: s.name })))) },
      { key: 'engines', label: 'Engines sent', kind: 'number', min: 0, max: 60, value: 1 }, { key: 'cause', label: 'Cause', kind: 'select', options: opts(setup?.causes) }, { key: 'text', label: 'What happened', kind: 'long', min: 10 },
      { key: 'hurt', label: 'People hurt', kind: 'number', min: 0, max: 10000, value: 0 }, { key: 'died', label: 'People who died', kind: 'number', min: 0, max: 10000, value: 0 }, { key: 'loss', label: 'Loss, about (Rs)', kind: 'money', optional: true, min: 0 },
      { key: 'photos', label: 'Photos', kind: 'files', optional: true, accept: 'image/*' }],
    rules: (v) => [[!!v['reachedAt'] && !!v['at'] && v['reachedAt'] < v['at'], 'reachedAt', 'Choose a time after the call'], [!!v['outAt'] && v['outAt'] < (v['reachedAt'] || v['at'] || ''), 'outAt', 'Choose a time after the engine reached']],
    body: ({ shape, ...v }) => ({ ...v, ...(b ? { buildingNo: b.buildingNo } : point(shape)) }),
    done: (x: FncFire) => (x.buildingNo ? `Fire ${x.fireNo} is saved. The building is looked at by ${dateText(x.reviewDue)}.` : `Fire ${x.fireNo} is saved.`),
  };
}

export function tieAsk(f: FncFire, fnc: FncService): Ask {
  return { heading: 'Which building burnt?', path: `/fires/${url(f.fireNo)}/building`, saveText: 'Tie it to this building', intro: `Buildings on the register within 150 m of ${f.place}. Its Fire NOC on that day is looked up, and a visit is planned.`,
    fields: [{ key: 'buildingNo', label: 'Building', kind: 'choice', missing: 'Choose the building. If none is right, put it on the register first', load: () => fnc.get<{ items: { buildingNo: string; name: string; address: string; metres: number }[] }>('/buildings-near', { lat: f.latitude, lng: f.longitude }).pipe(map((p) => p.items.map((b) => ({ value: b.buildingNo, text: b.name, help: `${b.address}, ${farText(b.metres)} away` })))) }],
    done: (x: FncFire) => `The fire is tied to ${x.name}. ${x.nocThenEn}.` };
}

export function causeAsk(f: FncFire, setup: FncSetup | null): Ask {
  return { heading: 'Cause and loss', path: `/fires/${url(f.fireNo)}/cause`, saveText: 'Save', fields: [{ key: 'cause', label: 'Cause', kind: 'select', options: opts(setup?.causes), value: f.cause }, { key: 'loss', label: 'Loss, about (Rs)', kind: 'money', optional: true, min: 0, value: f.loss ?? '' }], done: () => 'Saved.' };
}

// ---- the register, stations and hydrants ----------------------------------------------------------------------------------------------

/** From a licensed trade, what its licence says is filled in already. */
export function buildingAsk(setup: FncSetup | null, trade?: FncTrade): Ask {
  return {
    heading: 'Put a building on the register', path: '/buildings', saveText: 'Add the building', intro: trade ? 'What the trade licence says is filled in. Then the building can be visited, and action taken on it.' : 'For a building found without a Fire NOC. One with a NOC is on the register already.',
    fields: [{ key: 'name', label: 'Name', kind: 'text', min: 3, value: trade?.name }, { key: 'occupancy', label: 'Used as', kind: 'select', options: opts(setup?.occupancies.filter((o) => o.code !== 'EVENT')), value: trade?.occupancy ?? '' }, { key: 'address', label: 'Address', kind: 'text', min: 5, value: trade?.address }, { key: 'wardNo', label: 'Ward', kind: 'number', optional: true, min: 1, max: 999 },
      { key: 'shape', label: 'Mark it on the map', kind: 'shape', shape: 'point' }, { key: 'heightM', label: 'Height (m)', kind: 'number', min: 0, max: 300 }, { key: 'floors', label: 'Floors', kind: 'number', min: 1, max: 120 }, { key: 'builtUpSqm', label: 'Built-up area (sq m)', kind: 'number', min: 1, max: 1000000, value: trade?.areaSqm ? Math.round(trade.areaSqm) : '' },
      { key: 'occupants', label: 'Most people inside at once', kind: 'number', min: 0, max: 200000 }, { key: 'hazardous', label: 'Hazardous material stored', kind: 'text', optional: true }, { key: 'ownerName', label: 'Owner', kind: 'text', optional: true, value: trade?.ownerName ?? '' }, { key: 'ownerMobile', label: 'Owner’s mobile', kind: 'mobile', optional: true, value: trade?.ownerMobile ?? '' },
      { key: 'upin', label: 'Property tax number', kind: 'text', optional: true, value: trade?.upin ?? '' }, { key: 'licenceNo', label: 'Trade licence number', kind: 'text', optional: true, value: trade?.licenceNo ?? '' }],
    body: ({ shape, ...v }) => ({ ...v, ...point(shape) }), done: (x: FncBuildingRow) => `${x.name} is on the register as ${x.buildingNo}.`,
  };
}

export function goneAsk(b: Pick<FncBuildingRow, 'buildingNo' | 'name'>): Ask {
  return { heading: `Take ${b.name} off the register`, path: `/buildings/${url(b.buildingNo)}/gone`, saveText: 'Take it off', danger: true, intro: 'Its record is kept, but it is not visited or audited any more.', fields: [{ key: 'why', label: 'Why', kind: 'text', min: 5, hint: 'For example: pulled down' }], done: (x) => x.message };
}

export function stationAsk(s?: FncStation): Ask {
  return {
    heading: s ? `Change ${s.name}` : 'Add a fire station', path: s ? `/stations/${url(s.id)}` : '/stations', method: s ? 'put' : 'post', saveText: 'Save',
    fields: [{ key: 'name', label: 'Name', kind: 'text', min: 3, value: s?.name }, { key: 'engines', label: 'Fire engines', kind: 'number', min: 0, max: 100, value: s?.engines ?? 1 }, { key: 'address', label: 'Address', kind: 'text', optional: true, value: s?.address || '' }, { key: 'phone', label: 'Phone', kind: 'text', optional: true, value: s?.phone || '' },
      { key: 'shape', label: 'Mark it on the map', kind: 'shape', shape: 'point', value: s ? [[s.lng, s.lat]] : [] }, { key: 'open', label: 'Answers calls now', kind: 'tick', optional: true, value: s ? s.open : true }],
    body: ({ shape, ...v }) => ({ ...v, ...point(shape) }), done: (x: FncStation) => `${x.name} is saved.`,
  };
}

export function hydrantAsk(h: FncHydrant): Ask {
  return { heading: `Pressure at ${h.name}`, path: '/hydrants/tests', saveText: 'Save the test', fields: [{ key: 'bar', label: 'Pressure (bar)', kind: 'number', min: 0, max: 25 }, { key: 'note', label: 'Note', kind: 'text', optional: true }], body: (v) => ({ ...v, hydrantNo: h.id }), done: (x: FncHydrant) => `${x.name}: ${x.bar} bar.` };
}

// ---- an inspection --------------------------------------------------------------------------------------------------------------------

const afterFire = 'What caused the fire, and what has to change';
/** A visit to a building, ready for the inspection dialog; `items` come with the visit when it is opened. */
export function visitInspection(v: FncVisitRow, setup: FncSetup | null): FncInspection {
  return { heading: v.name, items: v.items || [], lat: v.latitude, lng: v.longitude, radiusM: setup?.visits?.radiusM ?? 100, slackM: setup?.visits?.gpsSlackM ?? 60, uploadTo: buildingFiles(v.buildingNo!), path: `/visits/${url(v.visitNo)}/report`, application: false, remarkNeeded: v.purpose === 'AFTER_FIRE' ? afterFire : undefined };
}

/** The joint inspection an application waits for. */
export function applicationInspection(a: FncApplication, setup: FncSetup | null): FncInspection {
  return { heading: a.buildingName, items: a.checklist, tests: a.tests || undefined, lat: a.lat, lng: a.lng, radiusM: setup?.visits?.radiusM ?? 100, slackM: setup?.visits?.gpsSlackM ?? 60, uploadTo: a.appNo, path: `/applications/${url(a.appNo)}/actions`, application: true };
}
