import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvAccess, GrvScan } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { cleanCode, forgetScan, labelUrl, rememberScan, waitingScan } from '../scan-utils';
import { GrvReportFormComponent } from './grv-report-form.component';

describe('Scanning a QR label', () => {
  afterEach(() => forgetScan());

  it('keeps a scanned code through sign-in, for half an hour', () => {
    expect(labelUrl('SL-00012', 'https://city.example')).toBe('https://city.example/q/SL-00012');
    rememberScan('sl-00012', 1000);
    expect(waitingScan(2000)).toBe('SL-00012');
    expect(waitingScan(1000 + 31 * 60 * 1000)).toBe('');
  });

  it('ignores anything that is not one of our codes', () => {
    expect(cleanCode('../admin')).toBe('');
    rememberScan('<script>');
    expect(waitingScan()).toBe('');
  });

  it('fills the place, offers only what can go wrong with it, and sends the code', () => {
    const sent: any[] = [];
    const kind = (code: string) => ({ code, nameEn: code, isActive: true, subcategories: [] });
    const access = { isCitizen: true, wards: [], departments: [{ code: 'E', nameEn: 'Engineering', isActive: true, categories: [kind('LIGHT_OUT'), kind('LIGHT_DAY'), kind('POTHOLE')] }] } as unknown as GrvAccess;
    const pole = { code: 'SL-00012', name: 'Pole', categoryCodes: ['LIGHT_OUT', 'LIGHT_DAY'], known: [], wardNumber: 14, wardName: 'Station Road' } as unknown as GrvScan;
    rememberScan('SL-00012');
    TestBed.configureTestingModule({ imports: [GrvReportFormComponent], providers: [{ provide: GrvService, useValue: { get: () => of(pole), post: (_: string, b: any) => { sent.push(b); return of({}); } } }] });
    const f = TestBed.createComponent(GrvReportFormComponent);
    f.componentRef.setInput('access', access);
    f.detectChanges();
    const c = f.componentInstance;
    expect(waitingScan()).toBe('');
    expect(c.groups()[0].categories.map((x) => x.code)).toEqual(['LIGHT_OUT', 'LIGHT_DAY']);
    c.f.description = 'It went off two nights ago';
    c.send();
    expect(c.problems().map((p) => p.fieldId)).toEqual(['grv-kinds']);
    c.f.categoryCode = 'LIGHT_OUT';
    c.send();
    expect(sent[0].assetCode).toBe('SL-00012');
    expect(sent[0].wardId).toBeNull();
  });
});
