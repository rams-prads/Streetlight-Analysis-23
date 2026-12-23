import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { DialogService } from '../../core/services/dialog.service';
import { PtxService } from '../../core/services/ptx.service';
import { ShowCause } from '../../core/models/ptx-more.model';
import { readCutover } from './admin/dialogs/cutover-form.component';
import { RecoveryPanelComponent } from './arrears/dialogs/recovery-panel/recovery-panel.component';
import { RateTableDialogComponent } from './billing/dialogs/rate-table-dialog/rate-table-dialog.component';
import { PlotDrawingComponent } from './cases/dialogs/plot-drawing.component';
import { PtxCitizenNoticesComponent } from './citizen/dialogs/citizen-notices/ptx-citizen-notices.component';
import { PtxCitizenRoomsComponent } from './citizen/dialogs/citizen-rooms/ptx-citizen-rooms.component';
import { ShowCauseNewComponent } from './orders/dialogs/show-cause-new.component';
import { ShowCauseStepComponent } from './orders/dialogs/show-cause-step.component';
import { disputeTag, showCauseTag } from './orders/order-words';
import { UlpinFormComponent } from './records/dialogs/parcel-forms.component';
import { PtxCalcSheetComponent } from './shared/ptx-calc-sheet.component';
import { PtxDocumentComponent } from './shared/ptx-document.component';

describe('Property Tax notices, rates, plots and declarations', () => {
  const sent: [string, any][] = [];
  const toasts: string[] = [];
  let answer: (path: string, body: any) => any;
  const api = {
    get: (path: string) => of(answer(path, null)),
    post: (path: string, body: any) => { sent.push([path, body]); return of(answer(path, body)); },
    verifyUrl: () => 'http://x/verify',
  };
  const make = (type: any, inputs: any): any => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  const wrong = (c: any) => c.errors().map((e: any) => e.fieldId);
  const notice = (over: any = {}) => ({
    caseNo: 'SCN-1', purpose: 'SETBACK_PENALTY', purposeName: 'Setback shortfall', purposeNameTe: 'సెట్‌బ్యాక్', upin: 'U1', status: 'REPLIED', grounds: 'The building is 4 ft too near.',
    proposed: '10% added', proposedAmount: 400, replyDays: 15, outcomes: ['CONFIRMED', 'REDUCED', 'DROPPED'], actions: ['DECIDE'], replyText: 'It was measured wrongly.', ...over,
  }) as unknown as ShowCause;

  beforeEach(() => {
    sent.length = toasts.length = 0;
    answer = () => ({});
    TestBed.configureTestingModule({
      providers: [provideRouter([]), { provide: PtxService, useValue: api }, { provide: DialogService, useValue: { showToast: (t: string) => toasts.push(t) } }],
    });
  });

  it('reads the old system’s totals from a sheet or a CSV file, naming the lines it cannot read', () => {
    const sheet = readCutover('Ward\tAssessments\tDemand\tArrears\n14\t4\t12,34,567.50\t2,500\n22\tfour\t1\t1');
    expect(sheet.rows).toEqual([{ wardNumber: 14, assessments: 4, annualDemand: '1234567.50', arrears: '2500', collection: '0' }]);
    expect(sheet.bad).toEqual([3]);
    expect(readCutover('35,4,9000,0,8000\n').rows[0].collection).toBe('8000');
  });

  it('says where each notice and dispute stands', () => {
    expect(showCauseTag({ status: 'DECIDED', outcome: 'DROPPED' })).toEqual({ tone: 'neutral', text: 'Dropped' });
    expect(showCauseTag({ status: 'DRAFT', outcome: null }).tone).toBe('pending');
    expect(disputeTag({ status: 'OPEN', outcome: null, stayActive: true })).toEqual({ tone: 'problem', text: 'Stayed' });
  });

  it('starts a notice from the record it belongs to', () => {
    const c = make(ShowCauseNewComponent, { start: { purpose: 'RECOVERY', ref: 'REC-7' } }).componentInstance;
    c.save();
    expect(sent).toEqual([['/show-causes', { purpose: 'RECOVERY', caseNo: 'REC-7' }]]);
    c.purpose = 'SETBACK_PENALTY';
    c.save();
    expect(wrong(c)).toEqual(['sc-ref']);
    expect(sent.length).toBe(1);
  });

  it('wants a smaller figure and reasons before an order reduces a penalty', () => {
    const f = make(ShowCauseStepComponent, { notice: notice(), action: 'DECIDE' });
    const c = f.componentInstance;
    expect(f.nativeElement.textContent).toContain('It was measured wrongly.');
    c.f.outcome = 'REDUCED';
    c.save();
    expect(wrong(c)).toEqual(['sc-amount', 'sc-text']);
    c.f.amount = 150;
    c.f.text = 'Partly accepted after the hearing.';
    c.save();
    expect(sent[0]).toEqual(['/show-causes/SCN-1/decide', { outcome: 'REDUCED', orderText: 'Partly accepted after the hearing.', amount: 150, effectiveFrom: null }]);
  });

  it('sends the hearing in the office’s own time', () => {
    const c = make(ShowCauseStepComponent, { notice: notice(), action: 'SET_HEARING' }).componentInstance;
    Object.assign(c.f, { date: '2027-01-12', time: '15:30', place: 'Revenue Section' });
    c.save();
    expect(sent[0][1].at).toBe('2027-01-12T15:30:00+05:30');
  });

  it('holds a warrant back until the owner has been heard', () => {
    const row = { caseNo: 'REC-1', upin: 'U1', wardNumber: 14, stage: 'DEMAND_NOTICE', nextStage: 'DISTRAINT_WARRANT', status: 'OPEN', needsShowCause: true, duesAtOpen: 10, currentDue: 10, openedAt: '2026-12-01', openedBy: 'x' };
    const f = make(RecoveryPanelComponent, { row, open: false });
    expect(f.componentInstance.blocked()).toBe(true);
    expect(f.componentInstance.hint()).toContain('asked for reasons');
    f.componentRef.setInput('row', { ...row, showCauseNo: 'SCN-1', showCauseOutcome: 'CONFIRMED' });
    expect(f.componentInstance.blocked()).toBe(false);
    f.componentRef.setInput('row', { ...row, stayOrderNo: 'IA 2' });
    expect(f.componentInstance.hint()).toContain('stayed by order IA 2');
  });

  it('lists what was taken off and added to the tax', () => {
    const c = make(PtxCalcSheetComponent, {}).componentInstance;
    c.sheet = { method: 'CAPITAL_VALUE', valueName: 'capital value', lines: [
      { kind: 'EXEMPTION', reliefKind: 'SCHEME', name: 'Weavers', percent: 20, relief: 100 }, { kind: 'SETBACK', shortfallFt: 4, percentOfTax: 10, amount: 50 },
      { kind: 'REVISION_LIMIT', fullTax: 900, annualTax: 600, percent: 15 }] };
    expect(c.extras().map((x: any) => x.sign + x.amount)).toEqual(['− 100', '+ 50', '− 300']);
    expect(c.extras()[0].text).toBe('Scheme benefit: Weavers, 20% off');
    expect([c.valueHead(), c.rateHead()]).toEqual(['Capital value', '₹/sq ft']);
  });

  it('asks only for what is not in dispute on a reminder', () => {
    const dues = { current: 0, arrears: 5000, interest: 100, fees: 0, netPayable: 5100 };
    const f = make(PtxDocumentComponent, { kind: 'NOTICE', notice: { noticeNo: 'N1', noticeType: 'REMINDER', upin: 'U1', content: { dues, disputed: 1100, amountAsked: 4000 } } });
    expect(f.nativeElement.textContent).toContain('4,000.00');
    expect(f.nativeElement.textContent).toContain('Held until the dispute is decided');
  });

  it('sends only the figures the chosen way of valuing uses', () => {
    const byUse = (v: any) => ({ RESIDENTIAL: v });
    const access = { wards: [{ wardNumber: 14 }], permissions: [], codes: { USAGE: [{ code: 'RESIDENTIAL', nameEn: 'Home' }], CONSTRUCTION: [{ code: 'RCC', nameEn: 'RCC' }], ROAD_CLASS: [], ROOFTOP_TYPE: [] } };
    const base = { version: 1, rules: { rateZones: { default: 'A', byWardNumber: {} }, monthlyRentalValuePerSqft: { A: byUse({ RCC: 1.5 }) }, taxRatePercentOfArv: byUse(17), occupancyFactor: { OWNER: 1 },
      depreciation: [{ fromAge: 0, toAge: null, percent: 0 }], cess: [], vacantLandRatePerSqydPerYear: { A: 12 }, minimumAnnualTax: 100, residentialExemptUptoArv: 600 } };
    const c = make(RateTableDialogComponent, { access, base }).componentInstance;
    c.pickMethod('UNIT_AREA');
    c.submit();
    expect(sent.length).toBe(0);
    expect(toasts[0]).toContain('tax percent');
    c.rules.taxRatePercentOfAnnualValue.RESIDENTIAL = 17;
    c.submit();
    expect(toasts[1]).toContain('Zone A');
    c.rules.unitAreaValuePerSqft.A.RESIDENTIAL.RCC = '18';
    c.submit();
    const rules = sent[0][1].rules;
    expect(rules.unitAreaValuePerSqft.A.RESIDENTIAL.RCC).toBe(18);
    expect('monthlyRentalValuePerSqft' in rules || 'taxRatePercentOfArv' in rules || 'roadWidthBands' in rules).toBe(false);
  });

  it('gives the parts of a plot their outline and area only after a cut', () => {
    answer = (_p, b) => ({ recordAreaSqyd: 200, approximate: true, parts: (b.lines.length ? [120, 80] : [200]).map((areaSqyd) => ({ areaSqyd, outline: { type: 'Polygon', coordinates: [] } })) });
    TestBed.overrideComponent(PlotDrawingComponent, { set: { template: '{{ note() }}' } });
    const f = TestBed.createComponent(PlotDrawingComponent);
    const got: any[] = [];
    f.componentInstance.drawn.subscribe((d) => got.push(d.map((p) => p.areaSqyd)));
    f.componentRef.setInput('upins', ['U1']);
    f.detectChanges();
    expect(got.at(-1)).toEqual([]);
    f.componentInstance.add({ start: [79, 17], end: [80, 18] });
    expect(got.at(-1)).toEqual([120, 80]);
    expect(f.componentInstance.note()).toContain('sample, not a survey');
    f.componentInstance.undo();
    expect(got.at(-1)).toEqual([]);
  });

  it('checks a national parcel number before it is sent', () => {
    const c = make(UlpinFormComponent, { parcel: { parcelNo: 'TMP-1' } }).componentInstance;
    c.ulpin = '12ab';
    c.save();
    expect(wrong(c)).toEqual(['ul-no', 'ul-from']);
    c.ulpin = '36ab1234567890';
    c.source = 'Survey letter 9';
    c.save();
    expect(sent[0]).toEqual(['/parcels/TMP-1/ulpin', { ulpin: '36AB1234567890', source: 'Survey letter 9' }]);
  });

  it('puts the notice waiting for the owner first, and sends the answer', () => {
    const items = [notice({ caseNo: 'SCN-OLD', status: 'DECIDED', actions: [] }), notice({ caseNo: 'SCN-NEW', status: 'ISSUED', actions: ['REPLY'], replyText: null })];
    const c = make(PtxCitizenNoticesComponent, { items, mobile: '9100000101' }).componentInstance;
    expect(c.notices()[0].caseNo).toBe('SCN-NEW');
    c.text['SCN-NEW'] = 'No';
    c.send(c.notices()[0]);
    expect(sent.length).toBe(0);
    expect(c.err('sc-text')).not.toBe('');
    c.text['SCN-NEW'] = 'The side wall is on my own land.';
    c.send(c.notices()[0]);
    expect(sent[0]).toEqual(['/citizen/show-causes/SCN-NEW/reply', { text: 'The side wall is on my own land.', documents: [], mobileNumber: '9100000101' }]);
  });

  it('takes rooms let to guests, on a floor the property has', () => {
    answer = (p) => (p === '/accommodation/kinds' ? [{ code: 'PG', name: 'Paying guest', nameTe: 'పీజీ' }] : { declarationNo: 'ACC-1' });
    const f = make(PtxCitizenRoomsComponent, { property: { upin: 'U1', floors: [{ floorNo: 1 }, { floorNo: 0 }, { floorNo: 1 }] }, mobile: '9100000101' });
    const c = f.componentInstance;
    expect(c.floors()).toEqual([0, 1]);
    c.send();
    expect(wrong(c)).toEqual(['room-kind', 'room-rooms', 'room-beds', 'room-area', 'room-from']);
    Object.assign(c.f, { kind: 'PG', rooms: 2, beds: 4, areaSqft: 300, startedOn: '2026-11-01' });
    c.send();
    expect(sent[0][1]).toMatchObject({ upin: 'U1', kind: 'PG', floorNo: 0, mobile: '9100000101', note: null });
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('ACC-1');
  });
});
