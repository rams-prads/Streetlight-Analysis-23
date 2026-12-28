import type { BpmStepApi } from '../../core/services/bpm.service';
import { Ask, AskField } from '../../shared/register';
import { siteButtons, siteField, sitePhotos, whereNeeded } from './bpm-site-steps';
import { BpmApplication, BpmNocAsk, BpmObjection, BpmSetup, BpmStepButton, at, blank, dayText, openNotice, rupees, today } from './bpm-utils';

/** The steps of an application that are asked as a form, and the buttons that open them. */

const enc = encodeURIComponent;

export function shortfallAsk(a: BpmApplication, s: BpmSetup): Ask {
  return {
    heading: 'Ask for what is missing', path: at(a, 'shortfall'), saveText: 'Send to the applicant',
    intro: `The applicant can be asked only once, so write down everything. They have ${s.shortfall.replyDays} days to reply, and the 21 days stand still until they do.`,
    fields: [{ key: 'items', label: 'What is missing', kind: 'long', hint: 'One thing on each line', min: 5 }],
    body: (v) => ({ items: String(v['items']).split('\n').map((x) => x.trim()).filter(Boolean) }), done: () => 'Sent. The 21 days stand still until the applicant replies.',
  };
}

export function replyAsk(a: BpmApplication): Ask {
  const items = a.shortfall?.items || [];
  return {
    heading: 'Reply to the town planning section', path: at(a, 'shortfall/reply'), saveText: 'Send the reply', intro: 'Answer every point. Photos and PDFs of up to 5 MB can go with each.',
    fields: items.flatMap<AskField>((x, i) => [{ key: `a${i}`, label: x.text, kind: 'long', missing: `Answer: ${x.text}` }, { key: `f${i}`, label: 'Papers for this point', kind: 'files', optional: true }]),
    body: (v) => ({ items: items.map((_, i) => ({ answer: v[`a${i}`].trim(), files: v[`f${i}`] })) }), done: () => 'Your reply is in. The 21 days run again from today.',
  };
}

export function appealAsk(a: BpmApplication, s: BpmSetup): Ask {
  return {
    heading: 'Appeal against the decision', path: at(a, 'appeal'), saveText: 'File the appeal', intro: `The ${s.appeal.to} decides within ${s.appeal.decideDays} days. You can appeal once.`,
    fields: [{ key: 'grounds', label: 'Why the decision is wrong', kind: 'long', min: 10 }, { key: 'files', label: 'Papers that show it', kind: 'files', optional: true }],
    body: (v) => ({ grounds: v['grounds'].trim(), files: v['files'] }), done: (x: BpmApplication) => `Your appeal ${x.appeal?.appealNo} is in. It is decided by ${dayText(x.appeal?.dueAt)}.`,
  };
}

export function acceptAsk(a: BpmApplication): Ask {
  return {
    heading: 'Accept the decision', path: at(a, 'accept'), saveText: 'Accept the decision', fields: [], intro: 'You will not be able to appeal afterwards. What the city owes you back can then be paid without waiting for the last day to appeal.',
    done: () => 'Thank you. The refund goes to the Commissioner now.',
  };
}

export function decideAppealAsk(a: BpmApplication): Ask {
  return {
    heading: `Decide appeal ${a.appeal?.appealNo}`, intro: a.appeal?.grounds, path: at(a, 'appeal/decide'), saveText: 'Give the decision',
    fields: [
      { key: 'allow', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Allow the appeal', help: a.appeal?.against === 'REVOKED' ? 'The permit is in force again' : 'The application is taken up again' }, { value: 'no', text: 'Dismiss it', help: 'The decision stands' }] },
      { key: 'decision', label: 'Reasons', kind: 'long', min: 5, hint: 'The applicant reads this' },
    ],
    body: (v) => ({ allow: v['allow'] === 'yes', decision: v['decision'].trim() }), done: (_, v) => (v['allow'] === 'yes' ? 'The appeal is allowed.' : 'The appeal is dismissed.'),
  };
}

export function mortgageAsk(a: BpmApplication): Ask {
  const m = a.mortgage!;
  return {
    heading: 'Give the mortgage deed', path: at(a, 'mortgage'), saveText: 'Send the deed',
    intro: `${m.pct}% of the built-up area, at least ${m.neededSqm} sq m, is mortgaged to the city at the sub-registrar's office. It is freed when the occupancy certificate is given.`,
    fields: [
      { key: 'where', label: 'Which part', kind: 'text', min: 3, value: m.where || '', hint: 'For example: Flat 302, third floor' }, { key: 'areaSqm', label: 'Its area (sq m)', kind: 'number', min: m.neededSqm, max: a.builtUpSqm, value: String(m.areaSqm ?? m.neededSqm) },
      { key: 'deedNo', label: 'Deed number', kind: 'text', min: 3, value: m.deedNo || '' }, { key: 'deedDate', label: 'Date of the deed', kind: 'date', max: today(), value: m.deedDate || '' },
      { key: 'office', label: 'Sub-registrar’s office', kind: 'text', min: 3, value: m.office || '' }, { key: 'files', label: 'Copy of the deed', kind: 'files', optional: true },
    ],
    body: ({ files, ...v }) => ({ ...v, file: files[files.length - 1] ?? null }), done: (x: BpmApplication) => (x.mortgage?.state === 'REGISTERED' ? 'The deed is recorded. Work can start.' : 'The deed is in. Work can start once it is checked.'),
  };
}

export function checkMortgageAsk(a: BpmApplication): Ask {
  const m = a.mortgage!;
  return {
    heading: `Check deed ${m.deedNo}`, path: at(a, 'mortgage/check'), saveText: 'Save the check', intro: `${m.areaSqm} sq m, ${m.where}, registered at ${m.office} on ${dayText(m.deedDate)}. At least ${m.neededSqm} sq m is needed.`,
    fields: [
      { key: 'ok', label: 'What you found', kind: 'choice', options: [{ value: 'yes', text: 'In order', help: 'Work can start' }, { value: 'no', text: 'Send it back' }] },
      { key: 'remark', label: 'What is wrong with it', kind: 'long', min: 3, hint: 'The owner reads this', when: (v) => v['ok'] === 'no' },
    ],
    body: (v) => ({ ok: v['ok'] === 'yes', remark: blank(v['remark']) }), done: (_, v) => (v['ok'] === 'yes' ? 'The deed is in order. Work can start.' : 'The deed was sent back to the owner.'),
  };
}

/** What was built, measured on site beside what was permitted. */
export function finishedAsk(a: BpmApplication, s: BpmSetup): Ask {
  const c = openNotice(a)!, part = c.kind === 'PART', m = c.measured || {}, points = c.checks.length ? c.checks : s.completion.checks;
  const num = (key: string, label: string, hint: string, value: number): AskField => ({ key, label, hint, kind: 'number', min: 0, value: String(value) });
  return {
    heading: part ? `Inspect ${c.partName}` : 'Inspect the finished building', path: at(a, 'completion/inspect'), saveText: 'Save the inspection',
    intro: 'Write what you measured. Up to 5% off is accepted, up to 10% can be charged, and anything beyond goes to Town Planning.',
    fields: [
      num('builtUpSqm', 'Built-up area (sq m)', part ? `${c.declaredSqm} declared for this part` : `${a.builtUpSqm} permitted`, m.builtUpSqm ?? c.declaredSqm), num('heightM', 'Height (m)', `${a.heightM} permitted`, m.heightM ?? c.heightM),
      num('frontM', 'Front setback (m)', `${a.setbackFrontM} permitted`, m.frontM ?? a.setbackFrontM), num('rearM', 'Rear setback (m)', `${a.setbackRearM} permitted`, m.rearM ?? a.setbackRearM), num('sideM', 'Side setbacks (m)', `${a.setbackSideM} permitted`, m.sideM ?? a.setbackSideM),
      ...points.map<AskField>((k) => ({ key: `c_${k.code}`, label: k.en, kind: 'tick', optional: true, value: c.checks.find((x) => x.code === k.code)?.ok === true })),
      siteField(a, s, 'the building'), sitePhotos(a),
      { key: 'conditions', label: 'What keeps people safe while the rest is built', kind: 'long', min: 5, hint: 'Printed on the certificate, for example: a separate gate and a covered walkway', value: c.conditions || '', when: () => part },
      { key: 'remark', label: 'Remark', kind: 'long', optional: true, hint: whereNeeded(a) ? 'Needed if you record this away from the building' : '' },
    ],
    body: (v) => ({
      builtUpSqm: v['builtUpSqm'], heightM: v['heightM'], frontM: v['frontM'], rearM: v['rearM'], sideM: v['sideM'], checks: Object.fromEntries(points.map((k) => [k.code, !!v[`c_${k.code}`]])),
      photos: v['photos'], spot: v['spot'] ?? null, remark: blank(v['remark']), conditions: part ? blank(v['conditions']) : null,
    }),
    done: (x: BpmApplication) => {
      const now = openNotice(x);
      if (now?.state === 'FIX') return `Saved. The owner has things to put right${now.planningCase ? ', and Town Planning has the case' : ''}.`;
      return x.penaltyDue > 0 ? `Saved. ${rupees(x.penaltyDue)} is charged for building more than the plan.` : 'Saved. The building is as permitted.';
    },
  };
}

export function nocAnswerAsk(n: Pick<BpmNocAsk, 'id' | 'authority'>, name: string, note = ''): Ask {
  return {
    heading: `${name}: what the department said`, path: `/nocs/${enc(n.id)}`, saveText: 'Record the answer', intro: note ? `${n.authority}. ${note}` : n.authority,
    fields: [
      { key: 'answer', label: 'Answer', kind: 'choice', value: 'RECEIVED', options: [{ value: 'RECEIVED', text: 'NOC given' }, { value: 'REFUSED', text: 'Refused' }] },
      { key: 'ref', label: 'Reference number of the NOC', kind: 'text', min: 2, when: (v) => v['answer'] === 'RECEIVED' }, { key: 'remark', label: 'Why it was refused', kind: 'long', min: 3, when: (v) => v['answer'] === 'REFUSED' },
    ],
    body: (v) => ({ answer: v['answer'], ref: blank(v['ref']), remark: blank(v['remark']) }), done: (_, v) => (v['answer'] === 'RECEIVED' ? `${name} is recorded.` : `The refusal of ${name} is recorded.`),
  };
}

export function askAgainAsk(n: Pick<BpmNocAsk, 'id' | 'authority' | 'remark'>, name: string): Ask {
  return {
    heading: `Ask again: ${name}`, path: `/nocs/${enc(n.id)}`, saveText: 'Ask again', intro: n.remark ? `${n.authority} refused: ${n.remark}` : n.authority,
    fields: [{ key: 'remark', label: 'What has changed since', kind: 'long', min: 3 }], body: (v) => ({ answer: 'ASK_AGAIN', remark: v['remark'].trim() }), done: () => `${name} is asked for again.`,
  };
}

export function objectionAsk(o: BpmObjection): Ask {
  return {
    heading: `Answer ${o.objectionNo}`, intro: `“${o.text}”`, path: `/objections/answer?no=${enc(o.objectionNo)}`, saveText: 'Give the answer',
    fields: [
      { key: 'upheld', label: 'What you found on site', kind: 'choice', options: [{ value: 'no', text: 'The permit stands', help: 'What the owner declared is true' }, { value: 'yes', text: 'The objection is right', help: 'The permit is cancelled and Town Planning takes the building' }] },
      { key: 'answer', label: 'Your finding', kind: 'long', min: 5 },
    ],
    body: (v) => ({ upheld: v['upheld'] === 'yes', answer: v['answer'].trim() }), done: (_, v) => (v['upheld'] === 'yes' ? 'The permit is cancelled and Town Planning has the case.' : 'The objection is answered. The permit stands.'),
  };
}

/** Checking an instant permit after it was given, or cancelling a permit; both can say the owner's word was false. */
export function revokeAsk(a: BpmApplication): Ask {
  return {
    heading: 'Revoke the permit', path: at(a, 'actions'), saveText: 'Revoke the permit', danger: true, intro: `${a.permitNo}, ${a.projectName}. The owner can appeal.`,
    fields: [
      { key: 'remark', label: 'Why it is revoked', kind: 'long', min: 5, hint: 'The owner reads this' },
      { key: 'falseWord', label: 'What the owner declared was not true', kind: 'tick', optional: true, hint: 'Town Planning then takes the building as a violation' },
    ],
    body: (v) => ({ action: 'REVOKE', remark: v['remark'].trim(), falseWord: !!v['falseWord'] }), done: (_, v) => `The permit is revoked${v['falseWord'] || a.commencedAt ? ' and Town Planning has the case' : ''}.`,
  };
}

export type { BpmStepButton } from './bpm-utils';

/** The buttons for the steps asked as forms, in the order they matter; the older ones are drawn by the page itself. */
export function stepButtons(a: BpmApplication, s: BpmSetup, api: BpmStepApi): BpmStepButton[] {
  const can = a.can, out: BpmStepButton[] = [];
  if (!can) return out;
  const add = (ok: boolean, text: string, icon: string, main: boolean, ask: () => Ask) => { if (ok) out.push({ text, icon, main, ask }); };
  const site = siteButtons(a, s, api);
  out.push(...site.filter((b) => b.first));
  add(can.reply, s.staff ? 'Enter the owner’s reply' : 'Reply to what is missing', 'ri-reply-line', !s.staff, () => replyAsk(a));
  add(can.mortgage, a.mortgage?.state === 'SENT_BACK' ? 'Correct the deed' : 'Give the mortgage deed', 'ri-bank-line', true, () => mortgageAsk(a));
  add(can.checkMortgage, 'Check the mortgage deed', 'ri-bank-line', true, () => checkMortgageAsk(a));
  const c = openNotice(a);
  add(can.inspectFinished, c?.inspectedAt ? 'Inspect it again' : 'Inspect what is finished', 'ri-ruler-2-line', !can.oc && !c?.inspectedAt, () => finishedAsk(a, s));
  if (can.complete.length) out.push({ text: can.complete.includes('FULL') ? 'The building is finished' : 'A part is finished', icon: 'ri-home-smile-line', main: can.complete.includes('FULL') && !can.pay, complete: true });
  out.push(...site.filter((b) => !b.first));
  add(can.decideAppeal, 'Decide the appeal', 'ri-scales-3-line', true, () => decideAppealAsk(a));
  add(can.appeal, 'Appeal', 'ri-scales-3-line', true, () => appealAsk(a, s));
  add(can.accept, 'Accept the decision', 'ri-check-line', false, () => acceptAsk(a));
  add(can.ask, 'Ask for what is missing', 'ri-mail-send-line', false, () => shortfallAsk(a, s));
  return out;
}
