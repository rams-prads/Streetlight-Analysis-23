import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { WaterAccess, WaterComplaint } from '../../core/models/water.model';
import { WaterService } from '../../core/services/water.service';
import { WaterCitizenAnswerComponent } from './dialogs/citizen-answer/water-citizen-answer.component';
import { WaterComplaintWorkComponent } from './dialogs/complaint-work/water-complaint-work.component';
import { WaterCrewFormComponent } from './dialogs/crew-form/water-crew-form.component';
import { WaterIncidentFormComponent } from './dialogs/incident-form/water-incident-form.component';

describe('Water calls, crews and area incidents', () => {
  const sent: any[] = [];
  let complaint: any;
  const api = {
    get: (path: string) => of(path.startsWith('/complaints/') ? complaint : path === '/crew-options' ? { people: [], skills: [] } : { items: [], total: 0 }),
    post: (path: string, body: any) => { sent.push([path, body]); return of({ message: 'Done' }); },
    put: (path: string, body: any) => { sent.push([path, body]); return of({}); },
  };
  const access = { permissions: ['complaint.work', 'dispatch.manage'], wards: [] } as unknown as WaterAccess;
  const make = (type: any, inputs: any): any => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };

  beforeEach(() => {
    sent.length = 0;
    complaint = { complaintNo: 'WCP-1', status: 'OPEN', onSite: true, ticketNo: 'GRV-1', callCode: 'LEAK', callNameEn: 'Leak', latitude: null, longitude: null, createdAt: '2026-12-20T05:00:00' };
    TestBed.configureTestingModule({ providers: [{ provide: WaterService, useValue: api }] });
  });

  it('asks for a photo and the place before work on the spot starts', () => {
    const c = make(WaterComplaintWorkComponent, { complaintNo: 'WCP-1', access }).componentInstance;
    c.choose('START');
    expect(c.problem()?.field).toBe('photo');
    c.f.photoRef = 'p1';
    expect(c.problem()?.field).toBe('place');
    Object.assign(c.f, { latitude: 18, longitude: 79, remark: 'Pipe is cracked' });
    c.submit();
    expect(sent[0][0]).toBe('/complaints/WCP-1/actions');
    expect(sent[0][1]).toMatchObject({ action: 'START', photoRef: 'p1', latitude: 18 });
  });

  it('lets only complaints from the grievance desk be sent back there', () => {
    const kinds = () => make(WaterComplaintWorkComponent, { complaintNo: 'WCP-1', access }).componentInstance.choices().map((x: any) => x.kind);
    expect(kinds()).toContain('RETURN');
    complaint = { ...complaint, ticketNo: null };
    expect(kinds()).not.toContain('RETURN');
  });

  it('will not add a crew that can do nothing', () => {
    const c = make(WaterCrewFormComponent, { access, options: { people: [], skills: [] } }).componentInstance;
    Object.assign(c.f, { name: 'Night crew', leadUsername: 'fitter' });
    c.save();
    expect(sent.length).toBe(0);
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['crew-skills']);
  });

  it('refuses an incident with a time already past or no wards', () => {
    const c = make(WaterIncidentFormComponent, { access }).componentInstance;
    Object.assign(c.f, { callCode: 'BURST', title: 'Burst main', eta: '2020-01-01T10:00' });
    c.save();
    expect(sent.length).toBe(0);
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['inc-eta', 'inc-areas']);
  });

  it('opens a complaint again only with a reason', () => {
    const c = make(WaterCitizenAnswerComponent, { complaint: complaint as WaterComplaint }).componentInstance;
    c.send(false);
    expect(sent.length).toBe(0);
    c.remark = 'Still leaking';
    c.send(false);
    expect(sent[0]).toEqual(['/complaints/WCP-1/answer', { fixed: false, remark: 'Still leaking' }]);
  });
});
