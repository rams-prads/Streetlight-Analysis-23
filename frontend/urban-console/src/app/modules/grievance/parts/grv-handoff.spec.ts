import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvAccess, GrvAreaIncident, GrvHandoffModule, GrvKind } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvAreaNotesComponent } from './grv-area-notes.component';
import { GrvHandoffEditComponent } from './grv-handoff-edit.component';
import { GrvTicketDrawerComponent } from './grv-ticket-drawer.component';

describe('Complaints handed to another module', () => {
  const sent: any[] = [];
  let ticket: any;
  const api = {
    get: () => of(ticket),
    put: (path: string, body: any) => { sent.push([path, body]); return of({ rules: [] }); },
    post: (path: string, body: any) => { sent.push([path, body]); return of({ message: 'Sent' }); },
  };
  const modules: GrvHandoffModule[] = [{ code: 'WTR', name: 'Water', on: true, work: [{ code: 'NO_WATER', nameEn: 'No water', nameTe: null }] }];
  const kind = { code: 'WATER', nameEn: 'Water supply', subcategories: [{ code: 'DRY', nameEn: 'No water' }, { code: 'BILL', nameEn: 'Bill' }] } as unknown as GrvKind;
  const staff = { isCitizen: false, permissions: ['ticket.transfer'], departments: [], wards: [], extension: {} } as unknown as GrvAccess;

  beforeEach(() => {
    sent.length = 0;
    TestBed.configureTestingModule({ imports: [GrvAreaNotesComponent, GrvHandoffEditComponent, GrvTicketDrawerComponent], providers: [{ provide: GrvService, useValue: api }] });
    ticket = {
      ticketNo: 'GRV-1', categoryEn: 'Water supply', categoryTe: null, categoryCode: 'WATER', priority: 'NORMAL', status: 'OPEN', requestType: 'COMPLAINT', description: 'No water', channel: 'PORTAL',
      createdAt: '2026-12-20T05:00:00', slaDueAt: '2026-12-25T05:00:00', evidence: [], timeline: [], can: { handOver: true }, areaIncidents: [],
      handoff: { moduleCode: 'PTX', moduleName: 'Property Tax', ref: null, status: 'NEEDS_NUMBER', incidentNo: null, numberName: 'property number', subjectNo: null },
    };
  });

  const edit = (rules: any[]) => {
    const f = TestBed.createComponent(GrvHandoffEditComponent);
    f.componentRef.setInput('kind', kind);
    f.componentRef.setInput('modules', modules);
    f.componentRef.setInput('rules', rules);
    f.detectChanges();
    return f;
  };

  it('sends only the rows that go to another module', () => {
    const f = edit([{ subcategoryCode: 'DRY', moduleCode: 'WTR', workCode: 'NO_WATER' }]);
    f.componentInstance.save();
    expect(sent).toEqual([['/handoffs/rules/WATER', { rules: [{ subcategoryCode: 'DRY', moduleCode: 'WTR', workCode: 'NO_WATER' }] }]]);
  });

  it('asks what the work is there before saving', () => {
    const f = edit([]);
    f.componentInstance.rows[0].moduleCode = 'WTR';
    f.componentInstance.save();
    expect(sent.length).toBe(0);
    expect(f.componentInstance.error()).toContain('Water supply');
  });

  it('will not send a complaint on without the number that module needs', () => {
    const f = TestBed.createComponent(GrvTicketDrawerComponent);
    f.componentRef.setInput('ticketNo', 'GRV-1');
    f.componentRef.setInput('access', staff);
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('cannot take it without a property number');
    f.componentInstance.choose('HAND_OVER');
    f.componentInstance.submit();
    expect(sent.length).toBe(0);
    expect(f.componentInstance.err('subject')).toContain('property number');
    f.componentInstance.f.subjectNo = ' GWMC-P-1 ';
    f.componentInstance.submit();
    expect(sent[0][0]).toBe('/tickets/GRV-1/actions');
    expect(sent[0][1]).toMatchObject({ action: 'HAND_OVER', subjectNo: 'GWMC-P-1' });
  });

  it('says when a known problem has run past its time', () => {
    const f = TestBed.createComponent(GrvAreaNotesComponent);
    const i = { ref: 'INC-1', title: 'Burst main', etaAt: '2026-12-20T05:00:00', etaPassed: false } as GrvAreaIncident;
    f.componentRef.setInput('incidents', [i, { ...i, ref: 'INC-2', etaPassed: true }]);
    f.detectChanges();
    const notes = [...f.nativeElement.querySelectorAll('.pj-citizen-note')].map((x: any) => x.textContent);
    expect(notes[0]).toContain('Expected to be fixed by');
    expect(notes[1]).toContain('taking longer');
  });
});
