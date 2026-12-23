import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { Parcel, ParcelUnit } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { sqyd } from '../assessment/floor-words';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, ptxList, wardChoice } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { StateNumberFormComponent, UlpinFormComponent } from './dialogs/parcel-forms.component';

const tagOf = (p: Parcel): PtxTagText => (p.status === 'RETIRED' ? { tone: 'neutral', text: 'Closed' } : p.provisional ? { tone: 'pending', text: 'Temporary number' } : { tone: 'done', text: 'National number' });

/** Every piece of land with its parcel number, its buildings and units, and their numbers old and new (SRS PTX-FR-002). */
@Component({
  selector: 'app-ptx-parcels',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, UlpinFormComponent, StateNumberFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Parcels and numbers" one="parcel" many="parcels" icon="ri-shape-line" [columns]="columns" [choices]="choices" placeholder="Parcel, property, old number or address"
      emptyHeading="No parcel numbers yet" emptyText="Give every property its parcel and unit number with one press." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (can('migration.run')) { <button listBar type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="number()"><app-icon name="ri-hashtag" [size]="18"></app-icon> Number the rest</button> }
      <div panel>
        <h3 class="ptx-pay-sub">On this land</h3>
        <ul class="ptx-units">
          @for (u of list.panelRow()?.units || []; track u.unitCode) {
            <li>
              <span><button type="button" class="pj-row-link" (click)="record(u)">{{ u.upin }}</button><span class="ptx-cell-note">{{ u.unitCode }}</span><span class="ptx-cell-note">{{ about(u) }}</span></span>
              @if (can('property.edit') && u.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-secondary" (click)="state(u)" [attr.aria-label]="'State number of ' + u.upin">State number</button> }
            </li>
          }
        </ul>
      </div>
      <ng-container panelFoot>
        @if (can('property.edit') && list.panelRow()?.provisional && list.panelRow()?.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-main" (click)="ulpin()">Enter the national number</button> }
      </ng-container>
    </app-ptx-list>
    @if (setting(); as p) { <app-ulpin-form [parcel]="p" (closed)="set($event)" /> }
    @if (stating(); as u) { <app-state-number-form [upin]="u.upin" [now]="u.stateNumber || ''" (closed)="stated($event)" /> }
  `,
})
export class PtxParcelsComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private router = inject(Router);
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly setting = signal<Parcel | null>(null);
  readonly stating = signal<ParcelUnit | null>(null);
  choices: PtxChoice[] = [];
  list!: ReturnType<typeof ptxList<Parcel>>;
  readonly columns: PtxColumn<Parcel>[] = [
    { head: 'Parcel', text: (p) => p.parcelNo }, { head: 'On it', text: (p) => (p.units.length === 1 ? p.units[0].upin : plural(p.units.length, 'property', 'properties')), sub: (p) => p.units[0]?.address || '' },
    { head: 'Ward', text: (p) => (p.wardNumber === null ? '' : `${p.wardNumber} · ${p.wardName}`), from: 'md' }, { head: 'Number', tag: tagOf },
  ];

  ngOnInit(): void {
    this.choices = [{ key: 'provisional', label: 'Number', options: [{ value: 'true', label: 'Temporary' }, { value: 'false', label: 'National (ULPIN)' }] },
      { key: 'status', label: 'State', options: [{ value: 'ACTIVE', label: 'In use' }, { value: 'RETIRED', label: 'Closed' }] }, wardChoice(this.access)];
    this.list = ptxList<Parcel>(this.ptx, '/parcels', this.choices, { status: 'ACTIVE' });
    this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  about(u: ParcelUnit): string {
    return [u.unitNo && `Unit ${u.unitNo}`, u.complexName, u.landShareSqyd !== null && `${sqyd(u.landShareSqyd)} of the land`, u.stateNumber && `State number ${u.stateNumber}`, u.oldAssessmentNo && `Old number ${u.oldAssessmentNo}`,
      u.status !== 'ACTIVE' && 'Closed'].filter(Boolean).join(', ');
  }

  readonly heading = (p: Parcel): string => p.parcelNo;
  readonly facts = (p: Parcel): PjSummaryRow[] => [
    ...fact('Ward', p.wardNumber === null ? '' : `${p.wardNumber} · ${p.wardName}`), ...fact('Numbered', dateText(p.createdAt)),
    ...fact('National number set', p.ulpinSetAt ? `${dateText(p.ulpinSetAt)}, by ${p.ulpinSetBy}` : ''), ...fact('From', p.ulpinSource),
  ];

  number(): void {
    this.busy.set(true);
    this.ptx.post<{ numbered: number }>('/parcels/backfill', {}).subscribe({
      next: (r) => { this.busy.set(false); this.outcome.set({ tone: 'ok', text: r.numbered ? `${plural(r.numbered, 'property', 'properties')} got a parcel and unit number.` : 'Every property already has its numbers.' }); this.list.load(); },
      error: (e) => { this.busy.set(false); this.outcome.set({ tone: 'error', text: `Not numbered: ${errorText(e)}` }); },
    });
  }

  record(u: ParcelUnit): void {
    this.list.closePanel();
    this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin: u.upin } });
  }

  ulpin(): void {
    this.setting.set(this.list.panelRow());
    this.list.closePanel();
  }

  state(u: ParcelUnit): void {
    this.list.closePanel();
    this.stating.set(u);
  }

  set(p: Parcel | null): void {
    this.setting.set(null);
    if (!p) return;
    this.outcome.set({ tone: 'ok', text: `The parcel is now ${p.parcelNo}, and its units follow it.` });
    this.list.load();
  }

  stated(r: unknown): void {
    const u = this.stating();
    this.stating.set(null);
    if (!r || !u) return;
    this.outcome.set({ tone: 'ok', text: `The state number of ${u.upin} is saved.` });
    this.list.load();
  }
}
