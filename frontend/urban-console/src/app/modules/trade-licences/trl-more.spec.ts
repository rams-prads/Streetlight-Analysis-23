import { TestBed } from '@angular/core/testing';
import { NEVER, of } from 'rxjs';
import { TrlService } from '../../core/services/trl.service';
import { askBody, askProblems, askShown, askStart } from '../../shared/register';
import { TrlNotesComponent } from './sections/desk/trl-notes.component';
import { TrlSheetComponent } from './sections/desk/trl-sheet.component';
import { TrlEnterprisesComponent } from './sections/trl-enterprises.component';
import { TrlVendorComponent } from './dialogs/vendor/trl-vendor.component';
import { floorText, spotProblem } from './shared/trl-spot.component';
import { TrlTotalComponent, rupees } from './shared/trl-total.component';
import { csvCells, windowRows } from './trl-file';
import { TRL_NAV } from './trl-nav';
import { charterAsk, counterAsk, dayFrom, findingAsk, heldAsk, meetingAsk, nomineeAsk, numberAsk, optionsAsk, placeAsk, surveyAsk } from './trl-steps';

const make = (type: any, inputs: any) => {
  const f = TestBed.createComponent<any>(type);
  Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
  f.detectChanges();
  return f;
};
const service = (more: any = {}) => {
  const forms = { get: () => NEVER, post: () => NEVER, put: () => NEVER, upload: () => NEVER };
  TestBed.configureTestingModule({ providers: [{ provide: TrlService, useValue: { ...forms, forms, blob: () => NEVER, pending: () => 0, ...more } }] });
};
const words = (f: any): string => f.nativeElement.textContent.replace(/\s+/g, ' ');

// the test browser has no modal dialogs
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };

describe('Trade Licences: the place in the building', () => {
  const p: any = { spot: null, kinds: [{ code: 'TOWER', name: 'Mobile tower', roof: true }, { code: 'ATM', name: 'ATM' }], floors: [-1, 0, 2] };

  it('names floors as people do', () => {
    expect([0, 2, -1].map(floorText)).toEqual(['Ground floor', 'Floor 2', 'Basement 1']);
  });

  it('asks for a floor unless it is on the roof or the whole building', () => {
    const a = placeAsk('TL-1', p);
    const says = (v: any) => askProblems(a, { ...askStart(a.fields), ...v }).map((x) => x.fieldId);
    expect(says({ kind: 'WHOLE' })).toEqual([]);
    expect(says({ kind: 'ATM' })).toEqual(['floorNo']);
    expect(says({ kind: 'TOWER' })).toEqual([]);
    expect(askShown(a, { ...askStart(a.fields), kind: 'TOWER' }).map((f) => f.key)).toEqual(['kind']);
  });

  it('sends the ground floor as a floor, not as nothing', () => {
    const a = placeAsk('TL-1', p);
    expect(askBody(a, { kind: 'ATM', floorNo: '0' })).toEqual({ kind: 'ATM', onRoof: false, floorNo: 0 });
    expect(askBody(a, { kind: 'TOWER', floorNo: '2' })).toEqual({ kind: 'TOWER', onRoof: true, floorNo: null });
    expect(spotProblem({ kind: 'ATM', floorNo: 0, onRoof: false }, true)).toBe('');
  });
});

describe('Trade Licences: money', () => {
  it('shows paise only when there are some', () => {
    expect(rupees(1000)).toBe('₹1,000');
    expect(rupees(1180.5)).toBe('₹1,180.50');
  });

  it('adds the fee, the late fee, the GST and the years ahead', () => {
    const f = make(TrlTotalComponent, { fee: 1000, lateFee: 250, latePercent: 25, gst: 180, gstPercent: 18, year: '2026-27', ahead: [{ yearLabel: '2027-28', fee: 1000, gst: 180 }] });
    expect(words(f)).toContain('₹2,610');
  });

  it('keeps one key for one payment', () => {
    const a = counterAsk('Take the fee', '/x', 118, 'x');
    expect(a.saveText).toBe('Take ₹118');
    expect(askBody(a, askStart(a.fields)).idempotencyKey).toBe(askBody(a, askStart(a.fields)).idempotencyKey);
    expect(counterAsk('x', '/x', 1, 'x').body!({}).idempotencyKey).not.toBe(a.body!({}).idempotencyKey);
  });
});

describe('Trade Licences: the note sheet', () => {
  const app = (more: any = {}): any => ({ applicationNo: 'AP-2026-00012', title: 'Tower', who: 'A', notes: [], status: 'PAYMENT_DUE', fee: 1000, toPay: 1180, ...more });

  it('offers the counter the whole amount, only once approved and only to a collector', () => {
    service();
    expect(make(TrlNotesComponent, { app: app(), permissions: ['counter.collect'] }).componentInstance.toTake()).toBe(1180);
    expect(make(TrlNotesComponent, { app: app(), permissions: [] }).componentInstance.toTake()).toBe(0);
    expect(make(TrlNotesComponent, { app: app({ status: 'WITH_DESK', toPay: null }), permissions: ['counter.collect'] }).componentInstance.toTake()).toBe(0);
  });

  it('says what the fee was taken for and shows the issued application', () => {
    service();
    const c = make(TrlNotesComponent, { app: app(), permissions: ['counter.collect'] }).componentInstance;
    let got: any; c.changed.subscribe((x: any) => (got = x));
    c.take();
    expect(c.asking().path).toBe('/applications/AP-2026-00012/pay-at-counter');
    c.taken({ text: 'Receipt R-1', answer: { application: app({ status: 'ISSUED' }) } });
    expect(got.status).toBe('ISSUED');
    expect(c.outcome().text).toBe('Receipt R-1');
  });
});

describe('Trade Licences: the application sheet', () => {
  it('shows the state’s day, the place, the enterprise and the GST', () => {
    service();
    const f = make(TrlSheetComponent, { app: {
      applicationNo: 'AP-1', title: 'Hi-Tel', who: 'A', where: 'Main Road', kindText: 'New licence', kind: 'NEW', receivedOn: '2026-12-01', channel: 'SINGLE_WINDOW', status: 'PAYMENT_DUE', checks: [], conditions: [], documents: [],
      fee: 1000, gst: 180, gstPercent: 18, toPay: 1180, spot: { kind: 'TOWER', kindName: 'Mobile tower', onRoof: true, floorNo: null, where: 'On the roof' },
      window: { ref: 'SW-9', decideBy: '2026-12-31', receivedOn: '2026-12-01' }, enterprise: { kindName: 'Startup', scaleName: null, number: 'DIPP1', register: 'Startup India', checkState: 'PENDING', checkText: 'To look up', note: null, noVisitsUntil: null },
    } });
    const t = words(f);
    ['mobile tower, on the roof', 'SW-9', '31 Dec 2026', 'DIPP1', 'GST of 18% adds ₹180', '₹1,180'].forEach((x) => expect(t).toContain(x));
  });
});

describe('Trade Licences: the single window file', () => {
  const head = 'Window Ref,trade code,Trade Name,applicant,mobile,Property Number,area_sqft,scale';

  it('reads quoted cells, commas and line breaks', () => {
    expect(csvCells('a,"b, ""c""",\r\n"x\ny",2\n\n')).toEqual([['a', 'b, "c"', ''], ['x\ny', '2']]);
  });

  it('matches headings however they are written, and leaves empty cells out', () => {
    expect(windowRows(`\uFEFF${head}\nSW-1,T01,"Rao, Sons",Rao,9876543210,PT-1,1200,\n`)).toEqual([
      { windowRef: 'SW-1', tradeCode: 'T01', tradeName: 'Rao, Sons', applicant: 'Rao', mobile: '9876543210', propertyNumber: 'PT-1', areaSqft: 1200 }]);
  });

  it('says what is wrong with a file it cannot use', () => {
    expect(windowRows('')).toContain('empty');
    expect(windowRows('name,mobile\nx,1')).toContain('windowRef');
    expect(windowRows(head)).toContain('no applications');
    expect(windowRows('[{"windowRef":')).toContain('not complete');
    expect(windowRows('{"rows":[{"windowRef":"SW-1"}]}')).toEqual([{ windowRef: 'SW-1' }]);
  });

  it('sends the rows and lists those left out', async () => {
    const sent: any[] = [];
    service({ post: (path: string, body: any) => { sent.push([path, body]); return of({ opened: [], known: 0, problems: [{ row: 1, windowRef: 'SW-1', why: 'No such property.' }], message: 'Nothing was opened.' }); } });
    const f = make(TrlEnterprisesComponent, { access: { permissions: ['enterprise.manage'], tenantId: 'T' } });
    f.componentInstance.tab.set('window');
    f.detectChanges();
    await f.componentInstance.load({ target: { files: [{ text: async () => `${head}\nSW-1,T01,Rao,Rao,9876543210,PT-1,5,` }], value: 'x' } } as any);
    f.detectChanges();
    expect(sent[0][0]).toBe('/single-window/load');
    expect(words(f)).toContain('Row 1, SW-1: No such property.');
  });
});

describe('Trade Licences: options and enterprises', () => {
  const o: any = { autoRenewal: true, maxYears: 3, forRisks: ['LOW'], remindDays: [30, 7], autoPayDays: 30, gst: [{ code: 'TOWER', name: 'Mobile towers', percent: 18 }], vendingFee: 100, startsOn: null, lastChange: null, canChange: true };

  it('sends every figure back, also those not asked for', () => {
    const a = optionsAsk(o);
    const v = { ...askStart(a.fields), autoRenewal: 'no', reason: 'Council resolution 12' };
    expect(askProblems(a, v)).toEqual([]);
    expect(askBody(a, v)).toEqual({ effectiveFrom: dayFrom(0), autoRenewal: false, autoPayDays: 30, maxYears: 3, remindDays: [30, 7], gst: { TOWER: 18 }, vendingFee: '100', reason: 'Council resolution 12' });
  });

  it('holds GST to 28 percent and reminders to five', () => {
    const a = optionsAsk(o);
    const v = { ...askStart(a.fields), reason: 'Council resolution 12', gst_TOWER: 40, remindDays: ['90', '60', '45', '30', '15', '7'] };
    expect(askProblems(a, v).map((x) => x.fieldId).sort()).toEqual(['gst_TOWER', 'remindDays']);
  });

  it('needs a note when a number is not in the register', () => {
    const e: any = { id: '1', name: 'X', number: 'U-1', register: 'Udyam' };
    const wrong = (found: boolean) => { const a = numberAsk(e, found); return askProblems(a, askStart(a.fields)).length; };
    expect([wrong(true), wrong(false)]).toEqual([0, 1]);
  });
});

describe('Trade Licences: street vending', () => {
  it('counts a vendor with a photo, a place and perhaps a nominee', () => {
    const a = surveyAsk([{ code: 'VZ-01', name: 'Station road', kind: 'FREE' } as any, { code: 'VZ-09', name: 'Fort', kind: 'NONE' } as any]);
    expect(a.fields.find((f) => f.key === 'zone')!.options).toEqual([{ value: 'VZ-01', text: 'Station road' }]);
    const v: any = { ...askStart(a.fields), name: 'Lalitha', goods: 'Flowers', place: 'Temple gate', timing: '6 am to 11 am' };
    expect(askProblems(a, v).map((x) => x.fieldId)).toEqual(['proof', 'proof-place']);
    v.proof = { photoRef: 'p.jpg', latitude: 17.9, longitude: 79.5 };
    expect(askProblems(a, v)).toEqual([]);
    expect(askBody(a, v)).toMatchObject({ photoRef: 'p.jpg', latitude: 17.9, nominee: null });
    v.nomineeName = 'Ravi';
    expect(askProblems(a, v).map((x) => x.fieldId)).toEqual(['nomineeRelation']);
    expect(askBody(a, { ...v, nomineeRelation: 'CHILD' }).nominee).toEqual({ name: 'Ravi', relation: 'CHILD', mobile: null });
    expect(Object.keys(askBody(a, v)).some((k) => k.startsWith('nominee') && k !== 'nominee')).toBe(false);
  });

  it('stops decisions when too few members came', () => {
    const members: any[] = [{ id: 'a', name: 'A', role: 'CHAIR' }, { id: 'b', name: 'B', role: 'VENDOR' }];
    const a = heldAsk({ meetingNo: 'M-1' } as any, members, { members: 2, quorum: 2 } as any, []);
    const v: any = { ...askStart(a.fields), present: ['a'], minutes: 'We met and spoke.', decisions: [{ text: 'Move the flower zone', reason: 'The road is widened', zone: '' }] };
    expect(askProblems(a, v)[0].text).toContain('Only 1 came');
    v.present = ['a', 'b'];
    expect(askProblems(a, v)).toEqual([]);
    expect(askBody(a, v).decisions[0].zone).toBeNull();
  });

  it('sends subjects, promises and findings as the server reads them', () => {
    const m = meetingAsk();
    expect(askBody(m, { onDate: '2027-01-05', place: 'Town hall', agenda: [{ text: ' New zone ' }] }).agenda).toEqual(['New zone']);
    const c = charterAsk({ version: 1, publishedOn: 'x', items: [{ promise: 'Give the ID card', days: 0 }] });
    expect(askBody(c, askStart(c.fields)).items).toEqual([{ promise: 'Give the ID card', days: 0 }]);
    const f = findingAsk({ auditNo: 'SA-1', on: '2026-06-01', auditor: 'X', findings: [{ text: 'No tap', doneOn: 'x' }, { text: 'No light', doneOn: null }] } as any);
    expect((f.path as any)(askBody({ ...f, body: undefined }, { ...askStart(f.fields), action: 'Light fitted' }))).toBe('/vending/social-audits/SA-1/findings/1/done');
  });

  it('warns that a nominee’s mobile has to be typed again', () => {
    const v: any = { covNo: 'C-1', surveyNo: 'S-1', nominee: { name: 'Ravi', relation: 'CHILD', hasMobile: true } };
    expect(nomineeAsk(v).fields.find((f) => f.key === 'mobile')!.hint).toContain('Type it again');
  });

  it('offers renewal only when it is due and the person may take money', () => {
    const vendor = (renewal: any): any => ({ id: '1', surveyNo: 'S-1', covNo: null, name: 'Lalitha', kind: 'STATIONARY', kindText: 'Fixed', goods: 'Flowers', status: 'CERTIFIED', zone: { name: 'Z', hours: 'x' }, survey: null, nominee: null, renewals: [], actions: [], disputes: [], renewal });
    const shown = (renewal: any, permissions: string[]) => {
      TestBed.resetTestingModule();
      service({ get: () => of(vendor(renewal)) });
      const f = make(TrlVendorComponent, { open: true, vendorNo: 'S-1', permissions });
      f.detectChanges();
      return words(f);
    };
    expect(shown({ canRenew: true, total: 118, gst: 18, validTo: '2032-01-01' }, ['counter.collect'])).toContain('Renew the certificate');
    expect(shown({ canRenew: true, total: 118, validTo: '2032-01-01' }, [])).not.toContain('Renew the certificate');
    expect(shown({ canRenew: false, reason: 'It can be renewed from 1 Oct 2030.' }, ['counter.collect'])).toContain('from 1 Oct 2030');
  });
});

describe('Trade Licences: the menu', () => {
  it('names every page in both languages, once', () => {
    const items = TRL_NAV.flatMap((g) => g.items);
    expect(items.every((i) => i.en && i.te && i.hint)).toBe(true);
    expect(new Set(items.map((i) => i.section)).size).toBe(items.length);
    ['enterprises', 'shared', 'options'].forEach((s) => expect(items.some((i) => i.section === s)).toBe(true));
  });
});
