import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { PtxAccess } from '../../../core/models/ptx.model';
import { Rainwater } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { RainwaterFormComponent } from './dialogs/rainwater-form.component';

const tagOf = (r: Rainwater): PtxTagText => (r.status === 'CERTIFIED' ? { tone: 'done', text: 'Certified' } : { tone: 'problem', text: 'Missing' });
const SOURCE: Record<string, string> = { OFFICER: 'Recorded by an officer', MANUAL: 'Recorded by an officer', BPM: 'Building Permission', BUILDING_PERMISSION: 'Building Permission' };

/** Rainwater harvesting certificates, and where one is required but missing (SRS PTX-FR-037). */
@Component({
  selector: 'app-ptx-rainwater',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, RainwaterFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Rainwater harvesting" one="property" many="properties" icon="ri-rainy-line" [columns]="columns" [choices]="choices" placeholder="Property, address or certificate"
      emptyHeading="No certificates recorded yet" emptyText="Record a certificate to give the rebate, or a property where one is required and missing." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="form.set({ row: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Record one</button> }
      <ng-container panelFoot>
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="change()">Record a change</button> }
      </ng-container>
    </app-ptx-list>
    @if (form(); as f) { <app-rainwater-form [row]="f.row" (closed)="saved($event)" /> }
  `,
})
export class PtxRainwaterComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly form = signal<{ row: Rainwater | null } | null>(null);
  readonly choices: PtxChoice[] = [{ key: 'status', label: 'State', options: [{ value: 'CERTIFIED', label: 'Certified' }, { value: 'MISSING', label: 'Required, but missing' }] }];
  readonly list = ptxList<Rainwater>(inject(PtxService), '/rainwater', this.choices);
  readonly columns: PtxColumn<Rainwater>[] = [
    { head: 'Property', text: (r) => r.upin || '', sub: (r) => r.address || '' }, { head: 'Ward', text: (r) => String(r.wardNumber ?? ''), from: 'lg' },
    { head: 'Certificate', text: (r) => r.certificateNo || 'None', sub: (r) => (r.validTo ? `Until ${dateText(r.validTo)}` : '') },
    { head: 'Recorded', text: (r) => dateText(r.recordedAt), from: 'md' }, { head: 'State', tag: tagOf },
  ];

  ngOnInit(): void {
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('concession.manage');
  }

  readonly heading = (r: Rainwater): string => r.upin || '';
  readonly facts = (r: Rainwater): PjSummaryRow[] => [
    ...placeFacts(r), ...fact('State', r.statusText), ...fact('Certificate', r.certificateNo, true), ...fact('Counts in the tax from', r.appliesFrom ? dateText(r.appliesFrom) : ''),
    ...fact('Note', r.note), ...fact('Source', SOURCE[r.source] || r.source), ...fact('Recorded', `${dateText(r.recordedAt)}, by ${r.recordedBy}`),
  ];

  change(): void {
    this.form.set({ row: this.list.panelRow() });
    this.list.closePanel();
  }

  saved(r: Rainwater | null): void {
    this.form.set(null);
    if (!r) return;
    const next = r.showCauseNo ? ` Show-cause notice ${r.showCauseNo} is prepared. Check it and send it from Show-cause notices.` : r.assessmentNo ? ` The tax was worked out again as ${r.assessmentNo}.` : '';
    this.outcome.set({ tone: 'ok', text: `${r.upin}: ${r.statusText}.${next}` });
    this.list.load();
  }
}
