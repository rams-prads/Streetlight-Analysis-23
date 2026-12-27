import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { map, tap } from 'rxjs';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { fact, RegisterApi, RegisterSpec, WorkRegisterComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { BpmRainMeterComponent } from '../parts/bpm-rain-meter.component';
import { BpmRainPaperComponent } from '../parts/bpm-rain-paper.component';
import { BpmRainRow, awayText, m3, partText, rainState } from '../bpm-site';
import { rainInspectAsk, rainReadyAsk, rainSeasonAsk, rainStandingAsk } from '../bpm-site-steps';
import { BpmSetup, dayText, errorText, sqm } from '../bpm-utils';

/** Every rainwater structure the city knows: with a permit or at a standing building, on a list or on a map, and its certificate on paper. */
@Component({
  selector: 'app-bpm-rain',
  standalone: true,
  imports: [...PJ_UI, IconComponent, WorkRegisterComponent, UchCityMapComponent, BpmRainMeterComponent, BpmRainPaperComponent],
  template: `
    @if (paperNo()) {
      <div class="pj-btn-row no-print fnc-cert-bar"><button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('rain')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back</button><button type="button" class="pj-btn pj-btn-main" [disabled]="!paper()" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button></div>
      @if (problem()) { <pj-error-state [heading]="problem()" (retry)="read()" /> } @else if (paper(); as p) { <app-bpm-rain-paper [rain]="p" /> } @else { <pj-skeleton shape="block" height="420px" /> }
    } @else if (setup()) {
      @if (setup()!.staff) {
        <div class="pj-figures">
          <pj-figure label="Goes into the ground" [value]="recharge().toLocaleString('en-IN', { maximumFractionDigits: 0 }) + ' m³'" context="Every year, from the structures that work" />
          <pj-figure label="Working and certified" [value]="'' + n('CERTIFIED')" [context]="n('STOPPED') ? n('STOPPED') + ' stopped working' : 'None has stopped working'" />
          <pj-figure label="To inspect" [value]="'' + n('ASKED')" [context]="'Within ' + setup()!.rain.inspectDays + ' days of asking'" />
          <pj-figure label="Check before the rains" [value]="'' + n('CHECK')" context="Certified ones, once a year" />
        </div>
      }
      <ng-template #more let-r><app-bpm-rain-meter [holds]="r.holdsM3" [needs]="r.needM3" /></ng-template>
      <ng-template #map let-rows><app-uch-city-map [marks]="marks(rows)" label="Map of the rainwater structures" height="min(62vh, 560px)" (go)="see($event)" /><ul class="bpm-key"><li><i></i>Works, or on its way</li><li><i class="late"></i>Not working or late</li></ul></ng-template>
      <pj-work-register [spec]="spec()" [api]="api" [more]="more" [mapView]="setup()!.staff ? map : null" />
    }
  `,
})
export class BpmRainComponent implements OnInit {
  /** The certificate to show in place of the list. */
  readonly paperNo = input('');
  readonly navigate = output<string>();
  readonly bpm = inject(BpmService);
  readonly setup = signal<BpmSetup | null>(null);
  readonly paper = signal<BpmRainRow | null>(null);
  readonly problem = signal('');
  readonly counts = signal<Record<string, number>>({});
  readonly recharge = signal(0);
  readonly n = (k: string) => this.counts()[k] ?? 0;

  /** The register draws its small map from a record's latitude and longitude. */
  readonly api: RegisterApi = {
    get: (path: string, q: Record<string, any> = {}) => this.bpm.get<any>(path, q).pipe(
      tap((p) => { if (path === '/rain' && p.counts) { this.counts.set(p.counts); this.recharge.set(p.rechargeM3); } }),
      map((p) => (p.items ? { ...p, items: p.items.map((r: any) => ({ ...r, latitude: r.lat, longitude: r.lng })) } : p))),
    post: (path: string, body: any) => this.bpm.post<any>(path, body), put: (path: string, body: any) => this.bpm.put<any>(path, body), upload: (b: Blob, name: string, to?: string) => this.bpm.upload(b, name, to || ''),
  };

  readonly spec = computed<RegisterSpec<BpmRainRow>>(() => {
    const s = this.setup()!, staff = s.staff, at = (r: BpmRainRow, step: string) => `/rain/${encodeURIComponent(r.rainNo)}/${step}`;
    return {
      path: '/rain', label: 'Rainwater structures', one: 'structure', many: 'structures', placeholder: 'Owner, address, certificate or property number', icon: 'ri-drop-line', emptyHeading: 'No rainwater structure here',
      emptyText: staff ? 'They come with a building permit, or from owners of standing buildings.' : 'If your building has a recharge pit or a tank, send it in. A certificate ends the charge for having none.',
      id: (r) => r.rainNo, title: (r) => r.ownerName, tag: (r) => { const [text, tone] = rainState(r); return r.late ? { text: 'Inspection late', tone: 'problem' } : { text, tone }; },
      groups: staff ? [{ value: '', text: 'All' }, { value: 'ASKED', text: 'To inspect', count: (p) => p.counts?.ASKED }, { value: 'FIX', text: 'To put right', count: (p) => p.counts?.FIX }, { value: 'CHECK', text: 'Check before the rains', count: (p) => p.counts?.CHECK },
        { value: 'STOPPED', text: 'Not working', count: (p) => p.counts?.STOPPED }, { value: 'CERTIFIED', text: 'Certified', count: (p) => p.counts?.CERTIFIED }, { value: 'DESIGN', text: 'Designs', count: (p) => p.counts?.DESIGN }] : undefined,
      columns: [
        { head: 'Owner', text: (r) => r.ownerName, note: (r) => r.rainNo, noteHead: 'Number' }, { head: 'Where', text: (r) => r.address, note: (r) => (r.wardNo ? `Ward ${r.wardNo}` : ''), noteHead: 'Ward', from: 'md' },
        { head: 'Holds', text: (r) => `${r.holdsM3} m³`, note: (r) => `${r.needM3} needed`, num: true }, { head: 'Certificate', text: (r) => r.certificateNo || 'None yet', note: (r) => (r.certificateNo ? `good until ${dayText(r.validTo)}` : r.dueAt && r.state === 'ASKED' ? `inspect by ${dayText(r.dueAt)}` : ''), from: 'md' },
      ],
      facts: (r) => [...fact('Address', r.address), ...fact('Property', r.upin), ...fact('Building permit', r.appNo), ...fact('Roof', sqm(r.roofSqm)), ...fact('Structure', r.parts.map(partText).join('; ')), ...fact('Goes into the ground', `${m3(r.rechargeM3)} a year`), ...fact('Certified by', `${r.engineerName}, ${r.engineerLicence}`),
        ...fact('Mobile', r.ownerMobile), ...fact('Inspected', r.inspectedAt ? `${dayText(r.inspectedAt)}, ${r.inspectedBy}` : ''), ...fact('Recorded from', awayText(r.awayM)), ...fact('What to put right', r.state === 'CERTIFIED' ? '' : r.remark), ...fact('Certificate', r.certificateNo), ...fact('Good until', r.validTo ? dayText(r.validTo) : ''),
        ...fact('Last check before the rains', r.seasonOn ? dayText(r.seasonOn) : ''), ...fact('Property Tax', r.taxNote)],
      actions: (r) => [
        ...(r.can?.inspect ? [{ text: 'Inspect it', ask: () => rainInspectAsk(r, s, { path: at(r, 'inspect'), uploadTo: `/rain/${encodeURIComponent(r.rainNo)}`, what: 'the building', needed: true, lat: r.lat, lng: r.lng }) }] : []),
        ...(r.can?.season ? [{ text: 'Record the check', ask: () => rainSeasonAsk(r) }] : []), ...(r.can?.ask ? [{ text: 'It is ready to inspect', ask: () => rainReadyAsk(at(r, 'ready'), s) }] : []),
        ...(r.certificateNo ? [{ text: 'See the certificate', run: () => this.navigate.emit('rain-certificate/' + r.rainNo) }] : []), ...(r.appNo ? [{ text: 'Open the application', run: () => this.navigate.emit(staff ? 'application/' + r.appNo : 'mine') }] : []),
      ],
      add: [{ text: 'Standing building', ask: () => rainStandingAsk(s, this.api) }], exports: staff,
    };
  });

  ngOnInit(): void {
    if (this.paperNo()) return this.read();
    this.bpm.get<BpmSetup>('/setup').subscribe({ next: (s) => this.setup.set(s), error: (e) => this.problem.set(errorText(e)) });
  }

  read(): void {
    this.problem.set('');
    this.bpm.get<BpmRainRow>(`/rain/${encodeURIComponent(this.paperNo())}`).subscribe({ next: (r) => (r.certificateNo ? this.paper.set(r) : this.problem.set('This structure has no certificate yet')), error: (e) => this.problem.set(errorText(e)) });
  }

  marks(rows: BpmRainRow[]): UchMark[] {
    return rows.filter((r) => r.lat != null && r.lng != null).map((r) => ({ id: r.rainNo, kind: 'booking', icon: 'ri-drop-line', lat: r.lat!, lng: r.lng!, title: r.ownerName, text: `${rainState(r)[0]}. Holds ${r.holdsM3} m³`, go: r.appNo ? 'application/' + r.appNo : 'rain?search=' + encodeURIComponent(r.rainNo), full: !!r.late || ['STOPPED', 'FIX'].includes(r.state) || !!r.ranOut }));
  }

  see(go: string): void {
    this.navigate.emit(go);
  }

  print(): void {
    window.print();
  }
}
