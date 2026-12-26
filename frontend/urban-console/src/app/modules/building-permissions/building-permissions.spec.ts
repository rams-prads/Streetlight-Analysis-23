import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { BpmService } from '../../core/services/bpm.service';
import { BpmCompletionComponent } from './dialogs/bpm-completion.component';
import { BpmCaseComponent } from './parts/bpm-case.component';
import { finishedAsk, mortgageAsk, nocAnswerAsk, objectionAsk, replyAsk, shortfallAsk, stepButtons } from './bpm-steps';
import { bpmNext, statusTone } from './bpm-utils';

const NO = { pay: false, schedule: false, inspect: false, noc: false, approve: false, reject: false, commence: false, stage: false, oc: false, revoke: false, postcheck: false, ask: false, reply: false, mortgage: false, checkMortgage: false,
  complete: [], inspectFinished: false, appeal: false, accept: false, decideAppeal: false };
const A = (more: any = {}): any => ({ appNo: 'BPA-1', projectName: 'Lakshmi Towers', status: 'SCRUTINY', route: 'SINGLE_WINDOW', use: 'APARTMENT', fee: 1000, penalty: 0, penaltyDue: 0, checklist: [], nocs: [], nocsPending: 0, nocsLate: 0, stages: [],
  completions: [], events: [], waits: [], shortfall: null, appeal: null, mortgage: null, objectionsOpen: 0, daysLeft: 12, decisionDue: '2026-12-30T00:00:00Z', builtUpSqm: 900, heightM: 12, setbackFrontM: 3, setbackRearM: 2, setbackSideM: 2, floors: 3, cellars: 0, ...more, can: { ...NO, ...more.can } });
const S: any = { shortfall: { askWithinDays: 10, replyDays: 15 }, appeal: { withinDays: 30, decideDays: 30, to: 'Commissioner' }, completion: { days: 15, papers: [], checks: [{ code: 'PARKING', en: 'Parking as planned' }, { code: 'WATER', en: 'Rain water pit' }] } };
const C = (more: any = {}): any => ({ id: 'c1', kind: 'PART', partName: 'Block A', units: [], papers: [], declaredSqm: 300, heightM: 12, dueAt: '2026-12-30T00:00:00Z', daysLeft: 4, state: 'NOTICE', inspectedAt: null, checks: [], photos: [], deviations: [], charge: 0, conditions: null, ...more });

describe('Building permissions: what happens next', () => {
  it('tells each side its own part while something is missing', () => {
    const a = A({ shortfall: { items: [{ text: 'Soil report' }, { text: 'Site photo' }], state: 'OPEN', replyBy: '2026-12-28T00:00:00Z', late: false } });
    expect(bpmNext(a, true).title).toContain('2 things missing');
    expect(bpmNext(a).title).toContain('Waiting for the applicant');
    expect(bpmNext(a).text).toContain('12 days will be left');
  });

  it('names late departments, and a refusal before anything waiting', () => {
    const a = A({ status: 'INSPECTION', inspectedAt: 'x', nocsPending: 2, nocsLate: 1, nocs: [{ state: 'ASKED' }, { state: 'ASKED' }] });
    expect(bpmNext(a).title).toBe('Waiting for 2 NOCs, 1 late');
    expect(bpmNext({ ...a, nocs: [{ state: 'REFUSED' }] } as any).title).toBe('1 department refused the NOC');
  });

  it('asks for the mortgage before work starts, and for the charge before the certificate', () => {
    const m = { state: 'DUE', pct: 10, neededSqm: 90 };
    expect(bpmNext(A({ status: 'APPROVED', mortgage: m }), true).title).toContain('Mortgage 90 sq m');
    expect(bpmNext(A({ status: 'APPROVED', mortgage: { ...m, state: 'REGISTERED' } })).title).toBe('Permit issued');
    const owes = A({ status: 'CONSTRUCTION', penaltyDue: 5000, completions: [C({ state: 'READY' })] });
    expect(bpmNext(owes).title).toContain('5,000 to pay');
    expect(statusTone(owes)).toBe('problem');
  });

  it('says what a finished part still waits for', () => {
    expect(bpmNext(A({ status: 'CONSTRUCTION', completions: [C({ state: 'READY' })], waits: ['The final Fire NOC is not in'] })).text).toBe('Still to come: The final Fire NOC is not in.');
    expect(bpmNext(A({ status: 'CONSTRUCTION', completions: [C({ state: 'READY' })] })).title).toBe('Ready: certificate for Block A');
  });

  it('gives the last day to appeal', () => {
    expect(bpmNext(A({ status: 'REJECTED', decisionRemark: 'Road too narrow', appealBy: '2027-01-20T00:00:00Z' }), true).text).toMatch(/^Road too narrow\. You can appeal until 20 Jan/);
  });
});

describe('Building permissions: forms', () => {
  it('offers only what the person may do', () => {
    expect(stepButtons(A(), S)).toEqual([]);
    expect(stepButtons(A({ can: { complete: ['PART'] } }), S).map((b) => b.text)).toEqual(['A part is finished']);
    expect(stepButtons(A({ can: { appeal: true, accept: true } }), S).map((b) => b.text)).toEqual(['Appeal', 'Accept the decision']);
  });

  it('sends one line for each missing thing', () => {
    expect(shortfallAsk(A(), S).body!({ items: ' Soil report \n\nSite photo\n' })).toEqual({ items: ['Soil report', 'Site photo'] });
  });

  it('answers every point, each with its own papers', () => {
    const ask = replyAsk(A({ shortfall: { items: [{ text: 'Soil report' }, { text: 'Site photo' }] } }));
    expect(ask.fields.map((f) => f.kind)).toEqual(['long', 'files', 'long', 'files']);
    expect(ask.body!({ a0: ' Done ', f0: [{ ref: 'r1' }], a1: 'Here', f1: [] })).toEqual({ items: [{ answer: 'Done', files: ['r1'] }, { answer: 'Here', files: [] }] });
  });

  it('asks for a reference or a reason, never both', () => {
    const f = nocAnswerAsk({ id: 'n1', authority: 'Irrigation' }, 'Irrigation NOC').fields;
    expect(f.filter((x) => !x.when || x.when({ answer: 'RECEIVED' })).map((x) => x.key)).toEqual(['answer', 'ref']);
    expect(f.filter((x) => !x.when || x.when({ answer: 'REFUSED' })).map((x) => x.key)).toEqual(['answer', 'remark']);
  });

  it('will not take a mortgage smaller than the city needs', () => {
    expect(mortgageAsk(A({ mortgage: { pct: 10, neededSqm: 90, state: 'DUE' } })).fields.find((f) => f.key === 'areaSqm')!.min).toBe(90);
  });

  it('asks for safety conditions only when a part is finished, and sends every check', () => {
    const part = finishedAsk(A({ completions: [C()] }), S), full = finishedAsk(A({ completions: [C({ kind: 'FULL', partName: null })] }), S);
    expect(part.fields.find((f) => f.key === 'conditions')!.when!({})).toBe(true);
    expect(full.fields.find((f) => f.key === 'conditions')!.when!({})).toBe(false);
    const sent = part.body!({ builtUpSqm: 300, heightM: 12, frontM: 3, rearM: 2, sideM: 2, c_PARKING: true, c_WATER: false, photos: [], remark: '', conditions: 'A gate' }) as any;
    expect(sent.checks).toEqual({ PARKING: true, WATER: false });
    expect(sent.conditions).toBe('A gate');
  });

  it('keeps the slash of an objection number out of the path', () => {
    expect(objectionAsk({ objectionNo: 'OBJ/2026/1', text: 'Road is 4 m' } as any).path).toBe('/objections/answer?no=OBJ%2F2026%2F1');
  });
});

describe('Building permissions: screens', () => {
  const FORM = { papers: [{ code: 'DRAWINGS', en: 'As-built drawings', file: true, needed: true }, { code: 'LIFT', en: 'Lift certificate', needed: false }], uses: [{ code: 'APARTMENT', en: 'Apartments' }], alreadyCertified: [], certifiedSqm: 0, fireNoc: true, days: 15,
    builtUpSqm: 900, heightM: 12, floors: 3, cellars: 0 };
  let sent: any[];
  const make = (type: any, inputs: any) => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  beforeEach(() => {
    sent = [];
    TestBed.configureTestingModule({ providers: [{ provide: BpmService, useValue: { get: () => of(FORM), post: (p: string, b: any) => { sent.push([p, b]); return of(A()); }, pending: () => 0 } }] });
  });

  it('starts the notice with a unit on every floor and refuses it half filled', () => {
    const c = make(BpmCompletionComponent, { a: A({ can: { complete: ['FULL', 'PART'] } }) }).componentInstance;
    expect(c.rows().map((r: any) => r.floor)).toEqual(['0', '1', '2']);
    expect(c.papers().map((p: any) => p.code)).toEqual(['DRAWINGS']);
    c.save();
    expect(sent).toEqual([]);
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['units', 'by0', 'ref0', 'file0']);
  });

  it('sends the units and papers once complete', () => {
    const c = make(BpmCompletionComponent, { a: A({ can: { complete: ['PART'] } }) }).componentInstance;
    c.part.set('Block A'); c.put(0, 'name', 'Flat 1'); c.put(0, 'area', '100'); c.paper(0, { by: 'Ar. Kavitha', ref: 'AB1', fileRef: 'f1' });
    c.save();
    expect(sent[0][0]).toBe('/applications/BPA-1/completion');
    expect(sent[0][1].units).toEqual([{ floorNo: 0, name: 'Flat 1', use: 'APARTMENT', areaSqm: 100 }]);
    expect(sent[0][1].partName).toBe('Block A');
  });

  it('lets the office answer for a department, but not for the fire cell, which answers by itself', () => {
    const nocs = [{ code: 'FIRE', en: 'Fire NOC', id: '1', state: 'ASKED', linkNo: 'FNC-1', authority: 'Fire', dueAt: null, reminders: 0 }, { code: 'WATER', en: 'Irrigation NOC', id: '2', state: 'ASKED', linkNo: null, authority: 'Irrigation', dueAt: null, reminders: 2 }];
    const el: HTMLElement = make(BpmCaseComponent, { a: A({ nocs, nocsPending: 2, can: { noc: true } }) }).nativeElement;
    expect([...el.querySelectorAll('button')].map((b) => b.textContent!.trim())).toEqual(['Record the answer of Irrigation NOC']);
    expect(el.textContent).toContain('reminded 2 times');
    expect(el.textContent).toContain('FNC-1');
  });
});
