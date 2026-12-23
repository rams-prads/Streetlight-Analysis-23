import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { LicenceOnHome, Segment } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList, wardChoice } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { SegmentFormComponent } from './dialogs/segment-form.component';
import { floorName, sqft } from './floor-words';

const tagOf = (s: Segment): PtxTagText => (s.status === 'ACTIVE' ? { tone: 'done', text: 'In use' } : { tone: 'neutral', text: 'Ended' });

/** Parts of buildings taxed at their own rate, rooftop installations, and licensed trades in buildings taxed as homes (SRS PTX-FR-009, 012, 013). */
@Component({
  selector: 'app-ptx-part-uses',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, SegmentFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="ptx-subtabs" role="tablist" aria-label="Part uses">
      <button type="button" role="tab" [class.active]="tab() === 'parts'" [attr.aria-selected]="tab() === 'parts'" (click)="show('parts')">Recorded</button>
      <button type="button" role="tab" [class.active]="tab() === 'licences'" [attr.aria-selected]="tab() === 'licences'" (click)="show('licences')">Trades in homes</button>
    </div>
    @if (tab() === 'parts') {
      <app-ptx-list [list]="list" label="Part uses" one="part use" many="part uses" icon="ri-layout-grid-line" [columns]="columns" [choices]="choices" placeholder="Occupant, licence, property or address"
        emptyText="Record a shop, an ATM or a tower so that only that part is taxed at its own rate." [heading]="heading" [panelTag]="tag" [facts]="facts">
        @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="form.set({ upin: '', licence: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Record a part use</button> }
        <ng-container panelFoot>
          @if (canManage && list.panelRow()?.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-secondary" (click)="end()">It has ended</button> }
        </ng-container>
      </app-ptx-list>
    } @else {
      <p class="ptx-muted">These trades have a licence, but the building is taxed as a home only. Record the part the trade uses.</p>
      <app-ptx-list [list]="homes" label="Trades in homes" one="trade" many="trades" icon="ri-store-2-line" [columns]="homeColumns" placeholder="Trade, licence, property or address"
        emptyHeading="Every licensed trade matches its tax" emptyText="A new licence at a home shows here by itself." [heading]="homeHeading" [facts]="homeFacts">
        <ng-container panelFoot>
          @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="fromLicence()">Record the part it uses</button> }
        </ng-container>
      </app-ptx-list>
    }
    @if (form(); as f) { <app-segment-form [access]="access" [upin]="f.upin" [licence]="f.licence" (closed)="saved($event)" /> }
  `,
})
export class PtxPartUsesComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private i18n = inject(PtxI18nService);
  private route = inject(ActivatedRoute);
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly tab = signal<'parts' | 'licences'>('parts');
  readonly form = signal<{ upin: string; licence: LicenceOnHome | null } | null>(null);
  choices: PtxChoice[] = [];
  list!: ReturnType<typeof ptxList<Segment>>;
  readonly homes = ptxList<LicenceOnHome>(inject(PtxService), '/licence-checks');

  readonly columns: PtxColumn<Segment>[] = [
    { head: 'Used by', text: (s) => s.occupant, sub: (s) => s.segmentNo }, { head: 'For', text: (s) => this.use(s) },
    { head: 'Property', text: (s) => s.upin || '', sub: (s) => s.address || '', from: 'md' }, { head: 'Area', text: (s) => sqft(s.areaSqft), num: true, from: 'lg' },
    { head: 'Tax a year', text: (s) => (s.annualTax === null ? '' : moneyExact(s.annualTax)), num: true }, { head: 'State', tag: tagOf },
  ];
  readonly homeColumns: PtxColumn<LicenceOnHome>[] = [
    { head: 'Trade', text: (l) => l.trade, sub: (l) => l.licenceNo }, { head: 'Property', text: (l) => l.upin || '', sub: (l) => l.address || '' },
    { head: 'Ward', text: (l) => String(l.wardNumber ?? ''), from: 'lg' }, { head: 'Licensed area', text: (l) => sqft(l.areaSqft), num: true, from: 'md' },
  ];

  ngOnInit(): void {
    this.choices = [
      { key: 'status', label: 'State', options: [{ value: 'ACTIVE', label: 'In use' }, { value: 'ENDED', label: 'Ended' }] },
      { key: 'kind', label: 'Kind', options: [{ value: 'PART', label: 'Part of a floor' }, { value: 'ROOFTOP', label: 'On the roof' }, { value: 'ACCOMMODATION', label: 'Guest rooms' }] }, wardChoice(this.access),
    ];
    this.list = ptxList<Segment>(this.ptx, '/segments', this.choices, { status: 'ACTIVE' });
    this.list.load();
    const upin = this.route.snapshot.queryParamMap.get('upin');
    if (upin && this.canManage) this.form.set({ upin, licence: null });
  }

  get canManage(): boolean {
    return this.access.permissions.includes('segment.manage');
  }

  show(tab: 'parts' | 'licences'): void {
    this.tab.set(tab);
    if (tab === 'licences' && !this.homes.loadedAt()) this.homes.load();
  }

  use(s: Segment): string {
    if (s.accommodation) return 'Guest rooms';
    const { ROOFTOP_TYPE, USAGE } = this.access.codes;
    return s.kind === 'ROOFTOP' ? this.i18n.name(ROOFTOP_TYPE?.find((c) => c.code === s.rooftopType), s.rooftopType || '') : this.i18n.name(USAGE?.find((c) => c.code === s.usageCode), s.usageCode);
  }

  readonly heading = (s: Segment): string => s.occupant;
  readonly facts = (s: Segment): PjSummaryRow[] => [
    ...fact('Number', s.segmentNo, true), ...placeFacts(s), ...fact('Used for', this.use(s)), ...fact('Where', s.kind === 'ROOFTOP' ? 'Roof' : floorName(s.floorNo)), ...fact('Area', sqft(s.areaSqft)),
    ...fact('Used by', s.occupancy === 'OWNER' ? 'The owner' : 'A tenant'), ...fact('Trade licence', s.licenceNo, true),
    ...fact('Dates', `${dateText(s.startOn)} to ${s.endOn ? dateText(s.endOn) : 'no last date'}`), ...fact('Tax a year', s.annualTax === null ? '' : moneyExact(s.annualTax)), ...fact('Why it ended', s.endReason),
  ];
  readonly homeHeading = (l: LicenceOnHome): string => l.trade;
  readonly homeFacts = (l: LicenceOnHome): PjSummaryRow[] => [
    ...fact('Trade licence', l.licenceNo, true), ...fact('Licence holder', l.ownerName), ...placeFacts(l), ...fact('Licensed area', sqft(l.areaSqft)), ...fact('Licence valid until', l.validTo ? dateText(l.validTo) : ''),
  ];

  fromLicence(): void {
    this.form.set({ upin: '', licence: this.homes.panelRow() });
    this.homes.closePanel();
  }

  async end(): Promise<void> {
    const s = this.list.panelRow()!;
    this.list.closePanel();
    const reason = await this.dialog.prompt({ title: `${s.occupant} no longer uses this part?`, message: 'The part goes back to the building’s own rate from this half-year.', inputLabel: 'What happened', required: true });
    if (!reason) return;
    this.ptx.post<Segment>(`/segments/${encodeURIComponent(s.segmentNo)}/end`, { reason }).subscribe({
      next: () => { this.outcome.set({ tone: 'ok', text: `${s.segmentNo} has ended. ${s.upin} is taxed without it from this half-year.` }); this.list.load(); },
      error: (e) => this.outcome.set({ tone: 'error', text: `${s.segmentNo} was not ended: ${errorText(e)}` }),
    });
  }

  saved(s: Segment | null): void {
    const licence = this.form()?.licence;
    this.form.set(null);
    if (!s) return;
    this.outcome.set({ tone: 'ok', text: `${s.occupant} at ${s.upin} is recorded as ${s.segmentNo}.${s.annualTax ? ` This part’s tax is ${moneyExact(s.annualTax)} a year.` : ''}` });
    this.list.load();
    if (licence) this.homes.load();
  }
}
