import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { OccupancyCertificate } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText } from '../../../shared/format/pj-format';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { OccupancyOpenComponent } from './dialogs/occupancy-open.component';
import { sqft, sqyd } from './floor-words';

const TAG: Record<OccupancyCertificate['status'], PtxTagText> = {
  WAITING: { tone: 'pending', text: 'Not opened' }, NEEDS_DETAILS: { tone: 'problem', text: 'Needs details' }, OPENED: { tone: 'done', text: 'Assessment opened' }, CLOSED: { tone: 'neutral', text: 'Closed' },
};
const tagOf = (o: OccupancyCertificate): PtxTagText => TAG[o.status];
const words = (s: string | null): string => (s || '').replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());

/** Occupancy certificates from Building Permission: each new building gets its first assessment (SRS PTX-FR-001). */
@Component({
  selector: 'app-ptx-occupancy',
  standalone: true,
  imports: [PtxListComponent, PtxOutcomeComponent, OccupancyOpenComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Occupancy certificates" one="certificate" many="certificates" icon="ri-community-line" [columns]="columns" [choices]="choices" placeholder="Certificate, permit, building or application"
      emptyText="Building Permission sends one here each time it issues an occupancy certificate." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (list.panelRow()?.message) { <p panelLead class="ptx-panel-note">{{ list.panelRow()!.message }}</p> }
      <ng-container panelFoot>
        @if (canOpen && waiting()) {
          <button type="button" class="pj-btn pj-btn-main" (click)="start()">Open the assessment</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="close()">No assessment needed</button>
        }
        @if (list.panelRow()?.applicationNo) { <button type="button" class="pj-btn pj-btn-secondary" (click)="application()">See the application</button> }
      </ng-container>
    </app-ptx-list>
    @if (opening(); as o) { <app-occupancy-open [access]="access" [row]="o" (closed)="opened($event)" /> }
  `,
})
export class PtxOccupancyComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private router = inject(Router);
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly opening = signal<OccupancyCertificate | null>(null);
  readonly choices: PtxChoice[] = [{ key: 'status', label: 'State', options: [{ value: 'TODO', label: 'To deal with' }, { value: 'OPENED', label: 'Assessment opened' }, { value: 'CLOSED', label: 'Closed' }] }];
  readonly list = ptxList<OccupancyCertificate>(inject(PtxService), '/occupancy-certificates', this.choices);
  readonly columns: PtxColumn<OccupancyCertificate>[] = [
    { head: 'Building', text: (o) => o.projectName || o.ocNo, sub: (o) => o.ocNo }, { head: 'Address', text: (o) => o.address || '', from: 'md' }, { head: 'Ward', text: (o) => String(o.wardNumber ?? ''), from: 'lg' },
    { head: 'Built-up area', text: (o) => sqft(o.builtupSqft), num: true, from: 'lg' }, { head: 'Received', text: (o) => dateText(o.receivedAt) }, { head: 'State', tag: tagOf },
  ];

  ngOnInit(): void {
    this.list.load();
  }

  get canOpen(): boolean {
    return this.access.permissions.includes('case.create');
  }

  waiting(): boolean {
    return ['WAITING', 'NEEDS_DETAILS'].includes(this.list.panelRow()?.status || '');
  }

  readonly heading = (o: OccupancyCertificate): string => o.projectName || o.ocNo;
  readonly facts = (o: OccupancyCertificate): PjSummaryRow[] => [
    ...fact('Certificate', o.ocNo, true), ...fact('Building permit', o.permitNo, true), ...fact('Address', o.address), ...fact('Ward', o.wardNumber), ...fact('Owner', o.ownerName), ...fact('Use', words(o.buildingUse)),
    ...fact('Plot', sqyd(o.plotSqyd)), ...fact('Built-up area', sqft(o.builtupSqft)), ...fact('Floors', o.floors), ...fact('Received', dateText(o.receivedAt)), ...fact('Application', o.applicationNo, true), ...fact('Property number', o.upin, true),
  ];

  start(): void {
    this.opening.set(this.list.panelRow());
    this.list.closePanel();
  }

  application(): void {
    const no = this.list.panelRow()?.applicationNo;
    this.list.closePanel();
    this.router.navigate(['/modules/ptx/cases'], { queryParams: { applicationNo: no } });
  }

  async close(): Promise<void> {
    const o = this.list.panelRow()!;
    this.list.closePanel();
    const reason = await this.dialog.prompt({ title: `No assessment for ${o.projectName || o.ocNo}?`, message: 'The certificate leaves the list. The reason stays in the audit trail.', inputLabel: 'Why', required: true });
    if (!reason) return;
    this.ptx.post(`/occupancy-certificates/${o.id}/close`, { reason }).subscribe({
      next: () => { this.outcome.set({ tone: 'ok', text: `${o.ocNo} is closed.` }); this.list.load(); },
      error: (e) => this.outcome.set({ tone: 'error', text: `Not closed: ${errorText(e)}` }),
    });
  }

  opened(o: OccupancyCertificate | null): void {
    this.opening.set(null);
    if (!o) return;
    this.outcome.set({ tone: 'ok', text: o.applicationNo ? `Application ${o.applicationNo} is opened for ${o.projectName || o.ocNo}. ${o.message || ''}` : o.message || 'Saved.' });
    this.list.load();
  }
}
