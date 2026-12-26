import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { FncService } from '../../core/services/fnc.service';
import { FeeDeskComponent, closeAsk, payAsk, refundsSpec } from '../../shared/fee-desk';
import { FncPlanComponent } from './dialogs/fnc-plan.component';
import { FncPlanChecksComponent } from './parts/fnc-plan-checks.component';
import { fncNext } from './fnc-utils';

const A = (more: any = {}): any => ({ appNo: 'FNC-1', buildingName: 'Lakshmi Towers', kind: 'PROVISIONAL', status: 'SCRUTINY', occupancy: 'RES', heightM: 17, floors: 5, builtUpSqm: 4500, checklist: [], events: [], planNeeded: true, planChecks: [], planOk: false, planAt: null, fee: 100, ...more });
const make = (type: any, inputs: any) => {
  const f = TestBed.createComponent<any>(type);
  Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
  f.detectChanges();
  return f;
};

describe('Fire NOC: a new building’s plan', () => {
  it('asks for the plan, then for the corrections, then says it is ready', () => {
    expect(fncNext(A(), true).title).toBe('Give the fire plan');
    expect(fncNext(A({ planAt: 'x', planChecks: [{ state: 'SHORT' }, { state: 'OK' }, { state: 'MISSING' }] })).title).toBe('2 points short of the building code');
    expect(fncNext(A({ planAt: 'x', planOk: true })).title).toBe('Fire plan in order: ready to issue');
  });

  it('counts a failed live test as something to put right', () => {
    expect(fncNext(A({ planNeeded: false, kind: 'FINAL', status: 'INSPECTION', inspectedAt: 'x', checklist: [{ code: 'A', ok: true }], tests: [{ code: 'H', ok: false }] })).title).toBe('1 safety measure not in order');
  });

  it('shows what falls short first, block by block', () => {
    const el: HTMLElement = make(FncPlanChecksComponent, { checks: [{ block: null, code: 'G', en: 'Gate', required: '6 m', proposed: '5 m', state: 'SHORT' }, { block: 'Block A', code: 'E', en: 'Exits', required: '2', proposed: '2', state: 'OK' }] }).nativeElement;
    expect(el.querySelector('.sum')!.textContent).toContain('1 point falls short');
    expect([...el.querySelectorAll('h4')].map((h) => h.textContent)).toEqual(['The way in for a fire engine', 'Block A']);
  });

  it('checks as it is filled in and will not send a block without its size', () => {
    const sent: any[] = [];
    TestBed.configureTestingModule({ providers: [{ provide: FncService, useValue: { post: (p: string, b: any) => { sent.push([p, b]); return of({ checks: [], planOk: true }); }, pending: () => 0 } }] });
    const c = make(FncPlanComponent, { a: A() }).componentInstance;
    expect(sent[0][0]).toBe('/plan-check?occupancy=RES');
    expect(sent[0][1].blocks[0].floorSqm).toBe(900);
    c.add();
    c.save();
    expect(sent.length).toBe(1);
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['b1_heightM', 'b1_floors', 'b1_builtUpSqm', 'b1_floorSqm']);
    c.drop(1);
    c.save();
    expect(sent[1][0]).toBe('/applications/FNC-1/plan');
  });
});

describe('The fee desk', () => {
  const due: any = { refNo: 'BPA-1', title: 'Permit fee', name: 'Asha', due: 1234.5, parts: [] };

  it('takes exactly what is owed, once', () => {
    expect(payAsk(due, 'key-1').body!({ mode: 'CASH', reference: '', payerName: '' })).toEqual({ mode: 'CASH', reference: null, payerName: null, refNo: 'BPA-1', amount: 1234.5, idempotencyKey: 'key-1' });
  });

  it('asks why only when the cash counted is different', () => {
    const why = closeAsk({ date: '2026-12-26', receipts: 2, cash: 500, other: 0 }).fields[1].when!;
    expect(why({ declaredCash: '500.00' })).toBe(false);
    expect(why({ declaredCash: '450' })).toBe(true);
    expect(why({ declaredCash: '' })).toBe(false);
  });

  it('lets only the person who may decide a refund decide it', () => {
    expect(refundsSpec().actions!({ canDecide: false } as any)).toEqual([]);
    expect(refundsSpec().actions!({ canDecide: true } as any).length).toBe(2);
  });

  it('splits today’s money into cash and the rest', () => {
    const api: any = { get: (p: string) => of(p === '/money/desk' ? { received: 900, receipts: 2, modes: [{ mode: 'CASH', count: 1, amount: 400 }, { mode: 'UPI', count: 1, amount: 500 }], last: [], openDays: [], cashier: true } : { items: [due], total: 1 }), post: () => of({}) };
    const f = make(FeeDeskComponent, { api, page: 'collect' });
    expect(f.componentInstance.by('CASH')).toBe(400);
    expect(f.componentInstance.others()).toBe('UPI 1');
    expect(f.nativeElement.textContent).toContain('Take the payment from Asha');
  });
});
