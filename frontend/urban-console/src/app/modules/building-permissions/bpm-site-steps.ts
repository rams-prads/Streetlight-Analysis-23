import { map, of } from 'rxjs';
import { moneyExact } from '../../shared/format/pj-format';
import { Ask, AskField, AskPreview, AskValues, RegisterApi } from '../../shared/register';
import type { BpmStepApi } from '../../core/services/bpm.service';
import { BpmDrawing, DRAWING_UNITS, measuredShort } from './bpm-drawing';
import { BpmChange, BpmRain, BpmRainPart, BpmRainRow, BpmVisitRow, CHANGE_KIND, changeLines, m3, partText } from './bpm-site';
import { BpmApplication, BpmSetup, BpmStepButton, at, blank, dayText, openNotice, rupees, sqm, today } from './bpm-utils';

/** The steps about the site: visits, stages, changes to the permit, rainwater, trees, building waste and RERA, each as a form. */

const lower = (t: string) => t.charAt(0).toLowerCase() + t.slice(1);
const trees = (n: number) => `${n} ${n === 1 ? 'tree' : 'trees'}`;

/** Whether what is recorded at this plot needs a position and a photo. Older applications and plots without a place on the map do not. */
export function whereNeeded(a: BpmApplication): boolean {
  return !!a.site?.newRules && a.lat != null;
}
export function siteField(a: BpmApplication, s: BpmSetup, what = 'the plot'): AskField {
  return { key: 'spot', label: 'Where you are', kind: 'place', optional: !whereNeeded(a), near: a.lat != null && a.lng != null ? { lat: a.lat, lng: a.lng, what, withinM: s.visits?.radiusM ?? 100 } : null };
}
export function sitePhotos(a: BpmApplication): AskField {
  return { key: 'photos', label: 'Photos taken there', kind: 'files', optional: !whereNeeded(a), missing: 'Add a photo taken there' };
}
const farHint = (a: BpmApplication) => (whereNeeded(a) ? 'Needed if you record this away from the plot' : '');
const licence = (label: string): AskField => ({ key: 'licenceNo', label, kind: 'text', min: 3, max: 60, hint: 'Checked against the city’s register of professionals' });

/** Looks a licence up while the form is open, so a wrong one is seen before it is sent. */
export function licencePreview(api: Pick<RegisterApi, 'get'>, key = 'licenceNo'): Ask['preview'] {
  return {
    ready: (v) => String(v[key] || '').trim().length >= 5,
    load: (v) => api.get('/professionals/check', { licence: v[key] }).pipe(map((r: any): AskPreview => !r.found
      ? { rows: [], ...(r.known === false ? { note: 'The city keeps no register, so the name is taken as given.' } : { problem: 'This licence is not in the city’s register.' }) }
      : r.state === 'ACTIVE' ? { rows: [{ label: r.kindEn, value: `${r.name}, licence good until ${dayText(r.validTo)}` }] }
        : { rows: [{ label: r.kindEn, value: r.name }], problem: r.state === 'SUSPENDED' ? 'This licence is suspended.' : `This licence ran out on ${dayText(r.validTo)}.` })),
  };
}

// ---- the site -----------------------------------------------------------------------------------------------------------------

const PUBLIC_LAND = [{ value: 'ROAD', text: 'Road' }, { value: 'FOOTPATH', text: 'Footpath' }, { value: 'DRAIN', text: 'Drain or nala' }, { value: 'OPEN_SPACE', text: 'Park or open space' }, { value: 'LAND', text: 'Other public land' }];
const sentOn = (a: BpmApplication) => a.events.filter((e) => e.action === 'SENT_TO_PLANNING').length;

/** The visit before the permit: the checklist, what stands on the plot, the road as measured. */
export function inspectAsk(a: BpmApplication, s: BpmSetup): Ask {
  return {
    heading: 'Record the site visit', path: at(a, 'actions'), saveText: 'Save the visit', intro: 'Tick what is in order. The road is measured again because the height allowed depends on it.',
    fields: [
      siteField(a, s), sitePhotos(a),
      ...a.checklist.map<AskField>((c) => ({ key: `c_${c.code}`, label: c.en, kind: 'tick', optional: true, value: c.ok === true })),
      ...(a.checklist.some((c) => c.code === 'ENCROACH') ? [{ key: 'encroachOn', label: 'What the encroachment stands on', kind: 'choice', options: PUBLIC_LAND, when: (v) => !v['c_ENCROACH'], hint: 'Town Planning is told and clears it. If there is none, tick the line above' } as AskField] : []),
      ...(a.keepFree?.length ? [{ key: 'inLimit', label: 'Something stands in the part to be kept free', kind: 'tick', optional: true, hint: `${a.keepFree.join('; ')}. Town Planning is told` } as AskField] : []),
      { key: 'boundaryOk', label: 'The boundary is as on the plan', kind: 'tick', optional: true, value: true },
      { key: 'roadWidthM', label: 'Width of the road (m)', kind: 'number', min: 0.5, max: 200, value: String(a.roadWidthM), hint: `${a.roadWidthM} m on the application` },
      { key: 'trees', label: 'Trees on the plot', kind: 'number', min: 0, max: 5000, value: '0', hint: 'The owner then has to list them before work starts' },
      { key: 'structures', label: 'What stands there already', kind: 'text', optional: true, max: 300 },
      { key: 'remark', label: 'What else was seen', kind: 'long', optional: true, hint: farHint(a) },
    ],
    body: (v) => ({
      action: 'INSPECT', remark: v['remark'] || '', spot: v['spot'], photos: v['photos'], checklist: Object.fromEntries(a.checklist.map((c) => [c.code, !!v[`c_${c.code}`]])),
      site: { boundaryOk: !!v['boundaryOk'], roadWidthM: v['roadWidthM'], structures: blank(v['structures']), trees: Math.round(v['trees'] || 0), inLimit: !!v['inLimit'] }, encroachOn: v['encroachOn'] || null,
    }),
    done: (x: BpmApplication) => (x.site?.far ? 'Saved. It was recorded away from the plot, so the Commissioner approves this one.' : x.checklist.every((c) => c.ok) ? 'Site visit saved: everything is in order.' : 'Site visit saved. Some checks failed.') + (sentOn(x) > sentOn(a) ? ' Town Planning was told what stands where it should not.' : ''),
  };
}

export function startAsk(a: BpmApplication, s: BpmSetup, api: RegisterApi): Ask {
  const certified = !!a.site?.newRules && (s.visits?.certificateRoutes || []).includes(a.route);
  return {
    heading: s.staff ? 'Record that work has started' : 'Tell us work has started', path: at(a, 'actions'), saveText: s.staff ? 'Record the start' : 'Send the notice',
    intro: certified ? 'The architect or engineer in charge signs for the works from here on.' : 'We inspect the building at plinth and roof level.',
    fields: certified ? [licence('Licence number of the architect or engineer'), siteField(a, s), sitePhotos(a)] : [], preview: certified ? licencePreview(api) : undefined,
    body: (v) => ({ action: 'COMMENCE', licenceNo: v['licenceNo'] ?? null, spot: v['spot'] ?? null, photos: v['photos'] ?? [] }),
    done: (x: BpmApplication) => (s.staff ? 'Work start recorded. Stage inspections follow.' : x.nextStage ? `Thank you. Tell us when this is reached: ${lower(x.nextStage.en)}.` : 'Thank you. Work can go on.'),
  };
}

/** The owner's notice that a stage is reached, on a professional's certificate. */
export function stageNoticeAsk(a: BpmApplication, s: BpmSetup, api: RegisterApi): Ask {
  const n = a.nextStage!, foot = n.measures === 'groundCover', allowed = foot ? a.groundCoverSqm : a.builtUpSqm;
  return {
    heading: `${n.en} is reached`, path: at(a, 'stage-notice'), saveText: 'Send the notice', intro: `Your architect or engineer measures and certifies it. Tall and big buildings, and some others picked by lot, are also inspected by the city within ${s.visits.stageDays} days.`,
    fields: [
      { key: 'measuredSqm', label: `${foot ? 'Footprint' : 'Built-up area'} as built (sq m)`, kind: 'number', min: 1, hint: `The plan allows ${sqm(allowed)}` }, licence('Licence number of the architect or engineer'), siteField(a, s), sitePhotos(a),
    ], preview: licencePreview(api),
    done: (x: BpmApplication) => {
      const w = x.site?.stageNotices.find((k) => k.state === 'WAITING');
      return w ? `The notice is in. It is inspected by ${dayText(w.dueAt)}.` : 'The certificate is accepted. You can build on.';
    },
  };
}

const shapeOf = (v: AskValues) => { const s = Object.fromEntries(['heightM', 'frontM', 'rearM', 'sideM'].filter((k) => v[k] != null && v[k] !== '').map((k) => [k, v[k]])); return Object.keys(s).length ? s : null; };

/** What the office, or the agency it was given to, measured at a stage. */
export function stageAsk(a: BpmApplication, s: BpmSetup): Ask {
  const n = a.nextStage!, foot = n.measures === 'groundCover', wait = a.site?.stageNotices.find((k) => k.state === 'WAITING' && k.stage === n.code);
  return {
    heading: `Inspect the ${lower(n.en)}`, path: at(a, 'actions'), saveText: 'Save the inspection', intro: wait ? `${wait.signedBy} certified ${sqm(wait.measuredSqm)}.${wait.why ? ` To inspect because: ${lower(wait.why)}.` : ''}` : undefined,
    fields: [
      ...(wait?.thirdName ? [{ key: 'who', label: 'Who measured it', kind: 'choice', value: 'AGENCY', options: [{ value: 'AGENCY', text: wait.thirdName, help: 'Enter their report' }, { value: 'OFFICE', text: 'I did' }] } as AskField] : []),
      { key: 'measuredSqm', label: `${foot ? 'Footprint' : 'Built-up area'} measured (sq m)`, kind: 'number', min: 1, hint: `The plan allows ${sqm(foot ? a.groundCoverSqm : a.builtUpSqm)}; up to ${s.deviation?.tolerancePct ?? 5}% more is tolerated` },
      ...(foot ? [] : [{ key: 'heightM', label: 'Height measured (m)', kind: 'number', min: 0.5, max: 300, optional: true, hint: `${a.heightM} m on the permit` } as AskField]),
      ...([['frontM', 'Gap in front (m)', a.setbackFrontM], ['rearM', 'Gap at the rear (m)', a.setbackRearM], ['sideM', 'Narrowest gap at the sides (m)', a.setbackSideM]] as const).map<AskField>(([key, label, was]) => ({ key, label, kind: 'number', min: 0, max: 200, optional: true, hint: `${was} m on the permit` })),
      siteField(a, s), sitePhotos(a),
      { key: 'remark', label: 'Remark', kind: 'long', optional: true, hint: farHint(a) },
    ],
    body: (v) => ({ action: 'STAGE', measuredSqm: v['measuredSqm'], remark: v['remark'] || '', spot: v['spot'], photos: v['photos'], agency: v['who'] === 'AGENCY', shape: shapeOf(v) }),
    done: (x: BpmApplication) => {
      const l = x.stages[x.stages.length - 1];
      if (l?.ok) return `${l.en} matches the plan (${l.deviationPct}%).`;
      const off = l?.rows?.filter((r) => r.state !== 'OK').map((r) => `${lower(r.en)} by ${r.pct}%`).join(', ') || `${l?.deviationPct}% over the plan`;
      return `${l?.en}: ${l?.rows ? `off the plan, ${off}` : off}. ${l?.beyond ? `That is too much for a charge${l.caseNo ? `, so Town Planning has it as ${l.caseNo}` : '. Town Planning has to be told'}.` : `${rupees(l?.penalty)} is charged.`}`;
    },
  };
}

export function assignAsk(a: BpmApplication, api: RegisterApi): Ask {
  const n = a.site?.stageNotices.find((k) => k.state === 'WAITING');
  return {
    heading: 'Who inspects it', path: at(a, 'stage-notice/assign'), saveText: 'Save', intro: n ? `${n.en}, to be inspected by ${dayText(n.dueAt)}.` : '',
    fields: [{ key: 'licenceNo', label: 'Inspection agency', kind: 'select', optional: true, none: 'The town planning section', value: n?.thirdParty || '',
      load: () => api.get('/professionals', { kind: 'INSPECTOR', state: 'ACTIVE', limit: 100 }).pipe(map((p: any) => p.items.map((x: any) => ({ value: x.licenceNo, text: x.name })))) }],
    done: (x: BpmApplication) => { const w = x.site?.stageNotices.find((k) => k.state === 'WAITING'); return w?.thirdName ? `Given to ${w.thirdName}.` : 'The town planning section inspects it.'; },
  };
}

export function recordsAsk(a: BpmApplication): Ask {
  return {
    heading: 'Look up the land records', path: at(a, 'records'), saveText: 'Look them up', intro: 'The owner and the plot are compared with Property Tax, the layout with Town Planning, and the professional with the city’s register.',
    fields: [{ key: 'landNo', label: 'Property, land or survey number', kind: 'text', optional: true, max: 60, value: a.site?.landNo || '', hint: 'As on the property tax bill or the land record' }], done: () => 'The records were looked up again.',
  };
}

// ---- changes to the permit ------------------------------------------------------------------------------------------------------

const PLAN: [string, string, number, boolean?][] = [
  ['heightM', 'Height (m)', 0.5], ['floors', 'Floors', 1, true], ['cellars', 'Cellars', 0, true], ['builtUpSqm', 'Built-up area (sq m)', 1], ['groundCoverSqm', 'Footprint (sq m)', 1], ['setbackFrontM', 'Front setback (m)', 0], ['setbackRearM', 'Rear setback (m)', 0],
  ['setbackSideM', 'Side setbacks (m)', 0], ['parkingSlots', 'Parking places', 0, true],
];

/** What is sent for a change, from the answers by name. With a drawing, what is measured on it takes the place of the sizes. */
export function changeBody(v: AskValues, a?: BpmApplication): any {
  const kind = v['kind'], drawingId = v['drawing']?.[0], size = (k: string) => (drawingId ? (a as any)[k] : v[k]);
  return {
    kind, reason: v['reason'], plan: kind === 'REVISE' ? { ...Object.fromEntries(PLAN.map(([k, , , whole]) => [k, whole ? Math.round(size(k) ?? 0) : size(k)])), ...(drawingId ? { drawingId } : {}) } : null,
    owner: kind === 'TRANSFER' ? { name: v['name'], mobile: v['mobile'], login: v['login'] ?? null } : null,
    papers: kind === 'TRANSFER' ? Object.keys(v).filter((k) => k.startsWith('p_')).flatMap((k) => (v[k] || []).map((file: string) => ({ code: k.slice(2), file }))) : [],
  };
}

export function changeAsk(a: BpmApplication, s: BpmSetup, api: BpmStepApi): Ask {
  const kinds = a.can?.change || [], ext = s.changes.extend, is = (k: string) => (v: AskValues) => v['kind'] === k;
  const help: Record<string, string> = { REVISE: 'The building will not be as on the permit', EXTEND: `Once more ${ext.years === 1 ? 'a year' : `${ext.years} years`}, at most ${ext.times} times`, TRANSFER: 'The plot is sold or passed on' };
  return {
    heading: 'Change the permit', path: at(a, 'changes'), saveText: 'Send it', intro: `It is decided within ${s.changes.days} days of paying the fee. The permit stays as it is until then.`,
    fields: [
      { key: 'kind', label: 'What changes', kind: 'choice', value: kinds.length === 1 ? kinds[0] : '', options: kinds.map((k) => ({ value: k, text: CHANGE_KIND[k], help: help[k] })) },
      { key: 'unit', label: 'Unit of the drawing', kind: 'select', options: DRAWING_UNITS, optional: true, none: 'As the file says', hint: 'Only if the file does not say it', when: (v) => is('REVISE')(v) && !v['drawing']?.length },
      { key: 'drawing', label: 'The new plan as a drawing', kind: 'files', optional: true, accept: '.dxf,.dwg', hint: 'A DXF file. The sizes are then measured on it', when: is('REVISE'),
        send: (file, v) => api.drawing<BpmDrawing>(file, v['unit'] || '').pipe(map((d) => ({ ref: d.id, name: `${file.name}: ${measuredShort(d)}` }))) },
      ...PLAN.map<AskField>(([key, label, min]) => ({ key, label, kind: 'number', min, value: String((a as any)[key]), hint: `${(a as any)[key]} on the permit`, when: (v) => is('REVISE')(v) && !v['drawing']?.length })),
      { key: 'name', label: 'Name of the new owner', kind: 'text', min: 2, when: is('TRANSFER') }, { key: 'mobile', label: 'Mobile of the new owner', kind: 'mobile', when: is('TRANSFER') },
      { key: 'login', label: 'E-mail they sign in with', kind: 'text', optional: true, max: 150, when: is('TRANSFER'), hint: 'The application then moves to their own page' },
      ...s.changes.transferPapers.map<AskField>((p) => ({ key: `p_${p.code}`, label: p.en, kind: 'files', when: is('TRANSFER') })),
      { key: 'reason', label: 'Why', kind: 'long', min: 5 },
    ],
    preview: {
      ready: (v) => v['kind'] === 'EXTEND' || (v['kind'] === 'REVISE' && !!v['drawing']?.length) || (v['kind'] === 'REVISE' && PLAN.every(([k]) => String(v[k] ?? '') !== '') && PLAN.some(([k]) => Number(v[k]) !== (a as any)[k])),
      load: (v) => api.post(at(a, 'changes/preview'), changeBody({ ...v, reason: v['reason'] && v['reason'].length > 4 ? v['reason'] : 'To be written' }, a)).pipe(map((r: any): AskPreview => {
        const bad = r.checks.filter((c: any) => !c.ok);
        return {
          rows: [...(r.wants.validUntil ? [{ label: 'Valid until', value: dayText(r.wants.validUntil) }] : []), ...r.fee.map((f: any) => ({ label: f.en, value: moneyExact(f.amount) })), { label: 'To pay', value: moneyExact(r.total), strong: true }],
          problem: bad.length ? `The new plan breaks: ${bad.map((c: any) => `${lower(c.en)}, needs ${c.required}`).join('; ')}.` : undefined,
          note: r.nocs?.length ? `These departments are asked again: ${r.nocs.map((n: any) => n.en).join(', ')}.` : undefined,
        };
      })),
    },
    body: (v) => changeBody(v, a), done: (x: BpmApplication) => { const c = x.site?.changes[x.site.changes.length - 1]; return c?.state === 'FEE_DUE' ? `Sent as ${c.changeNo}. Pay ${moneyExact(c.fee)} and it goes to the office.` : `Sent as ${c?.changeNo}.`; },
  };
}

export function withdrawChangeAsk(a: BpmApplication): Ask {
  const no = a.can!.withdrawChange!;
  return { heading: 'Take the change back', path: at(a, `changes/${encodeURIComponent(no)}/withdraw`), saveText: 'Take it back', intro: `${no} is not paid yet. The permit stays as it is.`, fields: [], done: () => 'The change is taken back. The permit stays as it is.' };
}

export function decideChangeAsk(a: { appNo: string; projectName: string }, c: Pick<BpmChange, 'changeNo' | 'kind' | 'wants' | 'before' | 'nocs'>): Ask {
  const what = changeLines(c, dayText).map((l) => `${l.label}: ${l.was} becomes ${l.now}.`).join(' '), why = (c.wants.reason || '').trim();
  const open = c.nocs.filter((n) => n.state === 'ASKED');
  return {
    heading: `Decide: ${lower(CHANGE_KIND[c.kind])}`, path: at(a, `changes/${encodeURIComponent(c.changeNo)}/decide`), saveText: 'Give the decision', intro: `${a.projectName}. ${what}${why ? ` Why: ${why}${/[.!?]$/.test(why) ? '' : '.'}` : ''}${open.length ? ` Still waiting for: ${open.map((n) => n.en).join(', ')}.` : ''}`,
    fields: [
      { key: 'ok', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Approve it', help: 'The permit is changed straight away' }, { value: 'no', text: 'Refuse it', help: 'The permit stays as it is' }] },
      { key: 'remark', label: 'Why it is refused', kind: 'long', min: 3, hint: 'The owner reads this', when: (v) => v['ok'] === 'no' },
    ],
    body: (v) => ({ ok: v['ok'] === 'yes', remark: blank(v['remark']) }), done: (_, v) => (v['ok'] === 'yes' ? 'The permit is changed.' : 'Refused. The permit stays as it was.'),
  };
}

// ---- RERA, waste, green features --------------------------------------------------------------------------------------------------

export function reraAsk(a: BpmApplication): Ask {
  return {
    heading: 'Registration with RERA', path: at(a, 'rera'), saveText: 'Record it', intro: `${a.site?.rera?.authority} has the permit as ${a.site?.rera?.ack}. Units cannot be assessed one by one for sale before this number is in.`,
    fields: [{ key: 'number', label: 'Registration number', kind: 'text', min: 6, max: 60 }, { key: 'on', label: 'Registered on', kind: 'date', min: a.approvedAt?.slice(0, 10), max: today() }], done: () => 'The registration is recorded.',
  };
}

export function wasteAsk(a: BpmApplication, s: BpmSetup): Ask {
  const w = a.site?.waste, rate = s.waste;
  const guess = (v: AskValues) => Math.round((a.builtUpSqm * rate.newTonnesPerSqm + Number(v['demolishSqm'] || 0) * rate.demolishTonnesPerSqm) * 10) / 10;
  return {
    heading: 'Building waste plan', path: at(a, 'waste'), saveText: 'Send the plan', intro: 'It goes to the solid waste section once the permit is issued.',
    fields: [
      { key: 'demolishSqm', label: 'Old building to pull down (sq m)', kind: 'number', min: 0, value: String(w?.demolishSqm ?? 0) }, { key: 'tonnes', label: 'Waste expected (tonnes)', kind: 'number', min: 0.1, optional: true, value: w?.sent && w.tonnes !== guess({ demolishSqm: w.demolishSqm }) ? String(w.tonnes) : '', hint: 'Leave empty to use the city’s estimate' },
      { key: 'reusePct', label: 'Used again on the site (%)', kind: 'number', min: 0, max: 100, value: String(w?.reusePct ?? 0) }, { key: 'carrier', label: 'Who carries it away', kind: 'text', min: 2, value: w?.carrier || '' },
      { key: 'goesTo', label: 'Where it goes', kind: 'text', min: 3, value: w?.goesTo || '' }, { key: 'kept', label: 'How it is kept on the plot until then', kind: 'text', min: 3, value: w?.kept || '' },
    ],
    rules: (v) => [[Number(v['tonnes'] || 0) > 0 && Number(v['tonnes']) < guess(v) / 10, 'tonnes', `The city’s estimate is ${guess(v)} tonnes. Check this figure`]], done: () => 'The building waste plan is in.',
  };
}

export function dropGreenAsk(a: BpmApplication): Ask {
  const left = a.site?.green?.features.filter((f) => !f.dropped) || [];
  return {
    heading: 'Green features that were not built', path: at(a, 'green/drop'), saveText: 'Take them off', intro: 'The rebate given for them has to be paid back before the certificate.',
    fields: [{ key: 'features', label: 'Not built', kind: 'many', options: left.map((f) => ({ value: f.code, text: f.en })) }, { key: 'remark', label: 'What was found', kind: 'long', min: 5 }], done: () => 'Recorded. What has to be paid back is added to the application.',
  };
}

// ---- rainwater --------------------------------------------------------------------------------------------------------------------

const asRow = (p: BpmRainPart) => ({ kind: p.kind, count: String(p.count), acrossM: String(p.acrossM), wideM: p.wideM == null ? '' : String(p.wideM), deepM: String(p.deepM) });
function partsField(s: BpmSetup, label: string, parts: BpmRainPart[] | undefined): AskField {
  const round = (row: AskValues) => !!s.rain.kinds.find((k) => k.code === row['kind'])?.round;
  return {
    key: 'parts', label, kind: 'rows', one: 'structure', value: parts?.length ? parts.map(asRow) : undefined,
    cells: [
      { key: 'kind', label: 'Kind', kind: 'select', options: s.rain.kinds.map((k) => ({ value: k.code, text: k.en })), value: s.rain.kinds[0]?.code }, { key: 'count', label: 'How many', kind: 'number', min: 1, max: 200, value: '1' },
      { key: 'acrossM', label: 'Long or across (m)', kind: 'number', min: 0.1, max: 50 }, { key: 'wideM', label: 'Wide (m)', kind: 'number', min: 0.1, max: 50, when: (r) => !round(r) }, { key: 'deepM', label: 'Deep (m)', kind: 'number', min: 0.1, max: 100 },
    ],
  };
}
const partsSent = (rows: any[]) => rows.map((p) => ({ ...p, count: Math.round(p.count), wideM: p.wideM ?? null }));
const partsDone = (v: AskValues) => (v['parts'] || []).every((r: AskValues) => r['kind'] && Number(r['count']) > 0 && Number(r['acrossM']) > 0 && Number(r['deepM']) > 0);
const FLUSH: AskField = { key: 'firstFlush', label: 'A first-flush device keeps the first dirty rain out', kind: 'tick', missing: 'A first-flush device is needed' };

function rainPreview(api: RegisterApi, roof: (v: AskValues) => number, extra: (v: AskValues) => boolean = () => true): Ask['preview'] {
  return {
    ready: (v) => partsDone(v) && roof(v) > 0 && extra(v),
    load: (v) => api.post(`/rain/preview?roofSqm=${roof(v)}`, { parts: partsSent(v['parts']), firstFlush: true, engineerLicence: v['engineerLicence']?.length > 2 ? v['engineerLicence'] : 'not given' }).pipe(map((r: any): AskPreview => ({
      rows: [{ label: 'These hold', value: m3(r.holdsM3), strong: true }, { label: 'This roof needs', value: m3(r.needM3) }, { label: 'Goes into the ground in a year', value: m3(r.rechargeM3) }], problem: r.ok ? undefined : 'Too small for this roof. Add a structure or make one bigger.',
    }))),
  };
}

export function rainAsk(a: BpmApplication, s: BpmSetup, api: RegisterApi): Ask {
  const r = a.site?.rain;
  return {
    heading: 'Rainwater design', path: at(a, 'rain'), saveText: 'Send the design', intro: `The roof is ${sqm(a.groundCoverSqm)}. One hard shower of ${s.rain.designRainMm} mm on it has to find room: ${m3(r?.needM3)}.`,
    fields: [partsField(s, 'What will be built', r?.parts), { ...FLUSH, value: r?.firstFlush ?? false }, { key: 'engineerLicence', label: 'Licence number of the engineer who certifies it', kind: 'text', min: 3, max: 60, value: r?.engineerLicence || a.architectLicence || '' }],
    preview: rainPreview(api, () => a.groundCoverSqm), body: (v) => ({ ...v, parts: partsSent(v['parts']) }), done: (x: BpmApplication) => `The design holds ${m3(x.site?.rain.holdsM3)} and is accepted.`,
  };
}

export function rainReadyAsk(path: string, s: BpmSetup): Ask {
  return { heading: 'The rainwater structure is ready', path, saveText: 'Ask for the inspection', intro: `We come within ${s.rain.inspectDays} days. The certificate is needed before the occupancy certificate.`, fields: [], done: () => `We inspect it within ${s.rain.inspectDays} days.` };
}

/** What an inspector measured where the structure stands: with a permit, or at a building that stands already. */
export function rainInspectAsk(r: BpmRain, s: BpmSetup, o: { path: string; what: string; needed: boolean; lat?: number | null; lng?: number | null; uploadTo?: string }): Ask {
  return {
    heading: 'Inspect the rainwater structure', path: o.path, saveText: 'Save the inspection', uploadTo: o.uploadTo, intro: `${(r.parts || []).map(partText).join('; ')}. It has to hold ${m3(r.needM3)}.`,
    fields: [
      { key: 'spot', label: 'Where you are', kind: 'place', optional: !o.needed, near: o.lat != null && o.lng != null ? { lat: o.lat, lng: o.lng, what: o.what, withinM: s.visits.radiusM } : null },
      { key: 'photos', label: 'Photos of the structure', kind: 'files', optional: !o.needed, missing: 'Add a photo of the structure' },
      partsField(s, 'As measured', r.built?.length ? r.built : r.parts), { ...FLUSH, optional: true, value: true }, { key: 'works', label: 'It is clean, joined to the roof and takes water', kind: 'tick', optional: true, value: true },
      { key: 'remark', label: 'What does not work', kind: 'long', min: 3, when: (v) => !v['works'] || !v['firstFlush'] },
    ],
    body: (v) => ({ ...v, parts: partsSent(v['parts']), remark: blank(v['remark']) }),
    done: (x: any) => { const n = x.site ? x.site.rain : x; return n.state === 'CERTIFIED' ? `Certified as ${n.certificateNo}, good until ${dayText(n.validTo)}.` : 'Saved. The owner is told what to put right.'; },
  };
}

export function rainSeasonAsk(r: BpmRainRow): Ask {
  const path = `/rain/${encodeURIComponent(r.rainNo)}`;
  return {
    heading: 'Check before the rains', path: `${path}/season`, uploadTo: path, saveText: 'Save the check', intro: `${r.ownerName}, ${r.address}. ${r.parts.map(partText).join('; ')}.`,
    fields: [
      { key: 'works', label: 'What you found', kind: 'choice', options: [{ value: 'yes', text: 'Clean and taking water' }, { value: 'no', text: 'Not working', help: 'The certificate stops until it is put right' }] },
      { key: 'photos', label: 'Photos', kind: 'files', optional: true }, { key: 'remark', label: 'What is wrong with it', kind: 'long', min: 3, when: (v) => v['works'] === 'no' },
    ],
    body: (v) => ({ works: v['works'] === 'yes', photos: v['photos'], remark: blank(v['remark']) }), done: (_, v) => (v['works'] === 'yes' ? 'Checked: it works.' : 'The certificate is stopped until it works again.'),
  };
}

/** A rainwater structure at a building that stands already. */
export function rainStandingAsk(s: BpmSetup, api: RegisterApi): Ask {
  return {
    heading: 'Rainwater structure at a standing building', path: '/rain', saveText: 'Send it', intro: `We inspect it within ${s.rain.inspectDays} days and give a certificate for ${s.rain.validYears} years. Property Tax and Water see it by themselves.`,
    fields: [
      { key: 'ownerName', label: 'Name of the owner', kind: 'text', min: 2, max: 150 }, { key: 'ownerMobile', label: 'Mobile', kind: 'mobile', optional: !s.staff }, { key: 'upin', label: 'Property number', kind: 'text', optional: true, max: 60, hint: 'From the property tax bill; it ends the charge for having none' },
      { key: 'address', label: 'Address', kind: 'text', min: 5, max: 300 }, { key: 'wardNo', label: 'Ward', kind: 'number', optional: true, min: 1, max: 500 }, { key: 'roofSqm', label: 'Size of the roof (sq m)', kind: 'number', min: 1 },
      { key: 'place', label: 'Where the building is', kind: 'shape', shape: 'point', missing: 'Mark the building on the map' }, partsField(s, 'What is built', undefined), FLUSH, { key: 'engineerLicence', label: 'Licence number of the engineer who certifies it', kind: 'text', min: 3, max: 60 },
    ],
    preview: rainPreview(api, (v) => Number(v['roofSqm'] || 0)),
    body: ({ place, ...v }) => ({ ...v, wardNo: v['wardNo'] == null ? null : Math.round(v['wardNo']), lat: place?.coordinates?.[1], lng: place?.coordinates?.[0], parts: partsSent(v['parts']) }), done: (x: any) => `Sent as ${x.rainNo}. We inspect it by ${dayText(x.dueAt)}.`,
  };
}

// ---- trees ------------------------------------------------------------------------------------------------------------------------

export function treesAsk(a: BpmApplication, s: BpmSetup): Ask {
  const t = s.trees, touched = (v: AskValues) => (v['trees'] || []).filter((r: AskValues) => r['what'] !== 'KEEP'), some = (v: AskValues) => touched(v).length > 0, last = a.site?.trees[a.site.trees.length - 1];
  return {
    heading: 'Trees on the plot', path: at(a, 'trees'), saveText: 'Send the list', intro: 'List every tree. One that has to go needs leave, new trees in its place and a deposit that comes back once they grow.',
    fields: [
      { key: 'trees', label: 'Every tree', kind: 'rows', one: 'tree', value: last?.trees.map((x) => ({ species: x.species, girthCm: String(x.girthCm), what: x.what })),
        cells: [{ key: 'species', label: 'Kind of tree', kind: 'text' }, { key: 'girthCm', label: 'Round the trunk (cm)', kind: 'number', min: 1, max: 2000 }, { key: 'what', label: 'What happens to it', kind: 'select', value: 'KEEP', options: [{ value: 'KEEP', text: 'It stays' }, { value: 'SHIFT', text: 'Moved elsewhere' }, { value: 'FELL', text: 'Felled' }] }] },
      { key: 'reason', label: 'Why they cannot stay', kind: 'long', min: 5, when: some }, { key: 'photos', label: 'Photos of the trees that go', kind: 'files', when: some, missing: 'Add a photo of the trees that go' },
    ],
    preview: { ready: some, load: (v) => {
      const n = (w: string) => v['trees'].filter((r: any) => r.what === w).length, fell = n('FELL'), move = n('SHIFT');
      return of({ rows: [{ label: 'New trees to plant', value: String(fell * t.plantPerFelled + move * t.plantPerMoved) }, { label: 'Deposit', value: moneyExact(fell * t.depositPerFelled + move * t.depositPerMoved), strong: true }], note: 'Paid only if the leave is given.' });
    } },
    body: (v) => ({ trees: v['trees'], reason: blank(v['reason']), photos: v['photos'] || [] }), done: (_, v) => (some(v) ? 'The list is in. The office answers about the trees that go.' : 'The list is in. Every tree stays.'),
  };
}

export function decideTreesAsk(a: { appNo: string }, c: { trees: { species: string; girthCm: number; what: string }[]; reason: string | null; caseNo: string }): Ask {
  const go = c.trees.map((t, i) => ({ t, i })).filter((x) => x.t.what !== 'KEEP'), said = (t: { species: string; girthCm: number; what: string }) => `${t.species}, ${t.girthCm} cm round, ${t.what === 'FELL' ? 'to fell' : 'to move'}`;
  const why = (c.reason || '').trim();
  return {
    heading: 'Decide about the trees', path: at(a, 'trees/decide'), saveText: 'Give the decision', intro: `${c.caseNo}. ${go.map((x) => said(x.t)).join('; ')}.${why ? ` Why: ${why}${/[.!?]$/.test(why) ? '' : '.'}` : ''}`,
    fields: [
      { key: 'ok', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Give leave', help: 'New trees have to be planted, with a deposit until they grow' }, { value: 'no', text: 'Refuse', help: 'Every tree stays' }] },
      { key: 'keep', label: 'These have to stay after all', kind: 'many', optional: true, options: go.map((x) => ({ value: String(x.i), text: said(x.t) })), when: (v) => v['ok'] === 'yes' && go.length > 1 },
      { key: 'remark', label: 'Why', kind: 'long', min: 3, hint: 'The owner reads this', when: (v) => v['ok'] === 'no' },
    ],
    body: (v) => ({ ok: v['ok'] === 'yes', keep: (v['keep'] || []).map(Number), remark: blank(v['remark']) }), done: (_, v) => (v['ok'] === 'yes' ? 'Leave is given once the deposit is paid.' : 'Refused. The trees stay.'),
  };
}

export function plantedAsk(a: BpmApplication): Ask {
  const c = a.site!.trees[a.site!.trees.length - 1];
  return {
    heading: 'New trees are planted', path: at(a, 'trees/planted'), saveText: 'Send it', intro: `${trees(c.toPlant)} have to be planted.`,
    fields: [{ key: 'count', label: 'How many', kind: 'number', min: c.toPlant, max: 5000, value: String(c.toPlant) }, { key: 'species', label: 'Which kinds', kind: 'text', min: 2, max: 200 }, { key: 'where', label: 'Where', kind: 'text', min: 3, max: 200 }, { key: 'photos', label: 'Photos', kind: 'files' }],
    body: (v) => ({ ...v, count: Math.round(v['count']) }), done: () => 'Thank you. We look at them once they have grown.',
  };
}

export function checkTreesAsk(a: BpmApplication, s: BpmSetup): Ask {
  const c = a.site!.trees[a.site!.trees.length - 1], n = c.planted.reduce((x, p) => x + p.count, 0);
  return {
    heading: 'Look at the trees', path: at(a, 'trees/check'), saveText: 'Save and close', intro: `${n ? `${trees(n)} planted` : 'Nothing planted yet'}. The deposit of ${moneyExact(c.deposit)} is given back for the ones that grow.`,
    fields: [
      ...(c.state === 'GIVEN' ? [{ key: 'notFelled', label: 'No tree was felled or moved after all', kind: 'tick', optional: true } as AskField] : []), { key: 'alive', label: 'Trees that grow', kind: 'number', min: 0, max: Math.max(n, c.toPlant), value: n ? String(n) : '0', when: (v) => !v['notFelled'] },
      { ...siteField(a, s), optional: true }, { ...sitePhotos(a), optional: true }, { key: 'remark', label: 'Remark', kind: 'long', optional: true },
    ],
    body: (v) => ({ ...v, alive: Math.round(v['alive'] ?? 0), notFelled: !!v['notFelled'] }), done: () => 'Closed. What is due back goes to Refunds.',
  };
}

/** The buttons for the steps about the site, in the order they matter. */
export function siteButtons(a: BpmApplication, s: BpmSetup, api: BpmStepApi): BpmStepButton[] {
  const can = a.can, x = a.site, out: BpmStepButton[] = [];
  if (!can || !x || !s.rain) return out;
  const add = (ok: unknown, text: string, icon: string, main: boolean, ask: () => Ask, first = false) => { if (ok) out.push({ text, icon, main, ask, first }); };
  const own = !s.staff, live = ['APPROVED', 'CONSTRUCTION'].includes(a.status), c = openNotice(a), held = !!x.startWaits.length;
  if (can.sign) out.push({ text: own ? 'Sign the undertakings' : 'Undertakings signed', icon: 'ri-quill-pen-line', main: true, sign: true, first: true });
  const change = x.changes.find((k) => k.changeNo === can.decideChange), tree = x.trees[x.trees.length - 1];
  add(change, change ? `Decide: ${lower(CHANGE_KIND[change.kind])}` : '', 'ri-file-edit-line', true, () => decideChangeAsk(a, change!), true);
  add(can.decideTrees, 'Decide about the trees', 'ri-plant-line', true, () => decideTreesAsk(a, tree), true);
  add(can.commence, own ? 'Tell us work has started' : 'Record work started', 'ri-hammer-line', true, () => startAsk(a, s, api), true);
  add(can.inspect, a.inspectedAt ? 'Visit again' : 'Record the site visit', 'ri-clipboard-line', !a.inspectedAt, () => inspectAsk(a, s), true);
  add(can.stage, a.nextStage ? `Inspect the ${lower(a.nextStage.en)}` : '', 'ri-ruler-2-line', !can.inspectFinished, () => stageAsk(a, s), true);
  add(can.stageNotice, a.nextStage ? `${a.nextStage.en} is reached` : '', 'ri-flag-line', own && !c, () => stageNoticeAsk(a, s, api), true);
  add(can.assign, x.stageNotices.some((n) => n.state === 'WAITING' && n.thirdParty) ? 'Change who inspects it' : 'Give it to an agency', 'ri-user-shared-line', false, () => assignAsk(a, api), true);
  add(can.inspectRain && x.rain.state !== 'DESIGN', 'Inspect the rainwater structure', 'ri-drop-line', x.rain.state === 'ASKED', () => rainInspectAsk(x.rain, s, { path: at(a, 'rain/inspect'), what: 'the plot', needed: whereNeeded(a), lat: a.lat, lng: a.lng }));
  add(can.rainReady, 'The rainwater structure is ready', 'ri-drop-line', own && !!c, () => rainReadyAsk(at(a, 'rain/ready'), s));
  add(can.rain, x.rain.state === 'NONE' ? 'Send the rainwater design' : 'Change the rainwater design', 'ri-drop-line', own && !!x.rain.short && a.status !== 'FEE_DUE', () => rainAsk(a, s, api));
  add(can.waste, x.waste?.sent ? 'Change the waste plan' : 'Send the waste plan', 'ri-recycle-line', own && !x.waste?.sent && a.status !== 'FEE_DUE', () => wasteAsk(a, s));
  add(can.plantTrees, 'New trees are planted', 'ri-seedling-line', own, () => plantedAsk(a));
  add(can.checkTrees && (live || a.status === 'OC_ISSUED'), 'Look at the trees', 'ri-seedling-line', false, () => checkTreesAsk(a, s));
  add(can.trees, x.trees.length ? 'List the trees again' : 'List the trees', 'ri-plant-line', own && held && x.startWaits.some((w) => /to be listed/.test(w)), () => treesAsk(a, s));
  add(can.rera, 'Enter the RERA number', 'ri-government-line', false, () => reraAsk(a));
  add(can.dropGreen, 'A green feature was not built', 'ri-leaf-line', false, () => dropGreenAsk(a));
  add(can.change?.length, 'Change the permit', 'ri-file-edit-line', false, () => changeAsk(a, s, api));
  add(can.withdrawChange, 'Take the change back', 'ri-arrow-go-back-line', false, () => withdrawChangeAsk(a));
  return out;
}

/** Where a visit leads: its application, or the rainwater register for a building without one. */
export function visitGoes(v: Pick<BpmVisitRow, 'appNo' | 'rainNo'>): string {
  return v.appNo ? `application/${v.appNo}` : `rain?search=${encodeURIComponent(v.rainNo || '')}`;
}
