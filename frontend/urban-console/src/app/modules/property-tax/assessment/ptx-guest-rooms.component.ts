import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { PtxAccess } from '../../../core/models/ptx.model';
import { Accommodation, UseCheck } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { ListingFormComponent, RoomDecideComponent, RoomFormComponent } from './dialogs/room-forms.component';
import { floorName, sqft } from './floor-words';

const TAG: Record<Accommodation['status'], PtxTagText> = {
  SUBMITTED: { tone: 'pending', text: 'To decide' }, ACCEPTED: { tone: 'done', text: 'Accepted' }, REJECTED: { tone: 'neutral', text: 'Refused' }, ENDED: { tone: 'neutral', text: 'Ended' },
};
const tagOf = (a: Accommodation): PtxTagText => TAG[a.status];
const CHECK: Record<UseCheck['kind'], PtxTagText> = {
  LISTING: { tone: 'pending', text: 'On offer, not declared' }, LICENCE: { tone: 'pending', text: 'Licensed, not declared' }, NO_LICENCE: { tone: 'info', text: 'Declared, no licence' },
};
const checkTag = (c: UseCheck): PtxTagText => CHECK[c.kind];

/** Guest rooms owners declare, and rooms on offer or licensed that nobody declared (SRS PTX-FR-032). */
@Component({
  selector: 'app-ptx-guest-rooms',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, RoomFormComponent, RoomDecideComponent, ListingFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="ptx-subtabs" role="tablist" aria-label="Guest rooms">
      <button type="button" role="tab" [class.active]="tab() === 'declared'" [attr.aria-selected]="tab() === 'declared'" (click)="show('declared')">Declared</button>
      <button type="button" role="tab" [class.active]="tab() === 'checks'" [attr.aria-selected]="tab() === 'checks'" (click)="show('checks')">To check</button>
    </div>
    @if (tab() === 'declared') {
      <app-ptx-list [list]="list" label="Guest rooms declared" one="declaration" many="declarations" icon="ri-hotel-bed-line" [columns]="columns" [choices]="choices" placeholder="Declaration, property or address"
        emptyText="Owners declare guest rooms from the citizen portal or at the counter." [heading]="heading" [panelTag]="tag" [facts]="facts">
        @if (canCreate) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Record guest rooms</button> }
        <ng-container panelFoot>
          @if (canManage && list.panelRow()?.status === 'SUBMITTED') { <button type="button" class="pj-btn pj-btn-main" (click)="decide()">Decide</button> }
        </ng-container>
      </app-ptx-list>
    } @else {
      <app-ptx-list [list]="checks" label="Guest rooms to check" one="place" many="places" icon="ri-search-eye-line" [columns]="checkColumns" placeholder="Name, property or address"
        emptyHeading="Nothing to check" emptyText="Rooms on offer or licensed that nobody declared show here." [heading]="checkHeading" [panelTag]="checkTag" [facts]="checkFacts">
        @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-secondary" (click)="noting.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Note rooms on offer</button> }
        <ng-container panelFoot>
          @if (canCreate && checks.panelRow()?.upin && checks.panelRow()?.kind !== 'NO_LICENCE') { <button type="button" class="pj-btn pj-btn-main" (click)="declare()">Record the rooms</button> }
          @if (canManage && checks.panelRow()?.listingId) { <button type="button" class="pj-btn pj-btn-secondary" (click)="clear()">Not guest rooms</button> }
        </ng-container>
      </app-ptx-list>
    }
    @if (adding()) { <app-room-form [upin]="forUpin" (closed)="saved($event)" /> }
    @if (deciding(); as d) { <app-room-decide [row]="d" (closed)="decided($event)" /> }
    @if (noting()) { <app-listing-form (closed)="noted($event)" /> }
  `,
})
export class PtxGuestRoomsComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  readonly tag = tagOf;
  readonly checkTag = checkTag;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly tab = signal<'declared' | 'checks'>('declared');
  readonly adding = signal(false);
  readonly noting = signal(false);
  readonly deciding = signal<Accommodation | null>(null);
  forUpin = '';
  readonly choices: PtxChoice[] = [{ key: 'status', label: 'State', options: (['SUBMITTED', 'ACCEPTED', 'REJECTED', 'ENDED'] as const).map((value) => ({ value, label: TAG[value].text })) }];
  readonly list = ptxList<Accommodation>(inject(PtxService), '/accommodation', this.choices);
  readonly checks = ptxList<UseCheck>(inject(PtxService), '/accommodation/checks');
  readonly columns: PtxColumn<Accommodation>[] = [
    { head: 'Property', text: (a) => a.upin || '', sub: (a) => a.address || '' }, { head: 'Kind', text: (a) => a.kindName }, { head: 'Rooms', text: (a) => String(a.rooms), num: true, from: 'md' },
    { head: 'Area', text: (a) => sqft(a.areaSqft), num: true, from: 'lg' }, { head: 'Declared', text: (a) => dateText(a.declaredAt), from: 'md' }, { head: 'State', tag: tagOf },
  ];
  readonly checkColumns: PtxColumn<UseCheck>[] = [
    { head: 'Place', text: (c) => c.title, sub: (c) => c.text }, { head: 'Property', text: (c) => c.upin || 'Not known yet', sub: (c) => c.address || '', from: 'md' }, { head: 'Why', tag: checkTag },
  ];

  ngOnInit(): void {
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('segment.manage');
  }

  get canCreate(): boolean {
    return this.access.permissions.includes('case.create');
  }

  show(tab: 'declared' | 'checks'): void {
    this.tab.set(tab);
    if (tab === 'checks' && !this.checks.loadedAt()) this.checks.load();
  }

  readonly heading = (a: Accommodation): string => `${a.kindName}, ${a.upin}`;
  readonly facts = (a: Accommodation): PjSummaryRow[] => [
    ...fact('Number', a.declarationNo, true), ...placeFacts(a), ...fact('Rooms and beds', `${plural(a.rooms, 'room')}, ${plural(a.beds, 'bed')}`), ...fact('Where', floorName(a.floorNo)), ...fact('Area', sqft(a.areaSqft)),
    ...fact('Let since', dateText(a.startedOn)), ...fact('Declared', dateText(a.declaredAt)), ...fact('Note', a.note), ...fact('Decided', a.decidedAt ? dateText(a.decidedAt) : ''), ...fact('Reason', a.decisionNote),
  ];
  readonly checkHeading = (c: UseCheck): string => c.title;
  readonly checkFacts = (c: UseCheck): PjSummaryRow[] => [...fact('What was found', c.text), ...placeFacts(c)];

  decide(): void {
    this.deciding.set(this.list.panelRow());
    this.list.closePanel();
  }

  declare(): void {
    this.forUpin = this.checks.panelRow()?.upin || '';
    this.checks.closePanel();
    this.adding.set(true);
  }

  async clear(): Promise<void> {
    const c = this.checks.panelRow()!;
    this.checks.closePanel();
    const note = await this.dialog.prompt({ title: `${c.title} is not guest rooms?`, message: 'It leaves this list. The note stays in the audit trail.', inputLabel: 'What you found', required: true });
    if (!note) return;
    this.ptx.post(`/accommodation/listings/${c.listingId}/clear`, { note }).subscribe({
      next: () => { this.outcome.set({ tone: 'ok', text: `${c.title} is cleared.` }); this.checks.load(); },
      error: (e) => this.outcome.set({ tone: 'error', text: `Not cleared: ${errorText(e)}` }),
    });
  }

  saved(a: Accommodation | null): void {
    this.adding.set(false);
    this.forUpin = '';
    if (!a) return;
    this.outcome.set({ tone: 'ok', text: `${a.declarationNo} is recorded for ${a.upin}. It counts in the tax once it is accepted.` });
    this.list.load();
    if (this.checks.loadedAt()) this.checks.load();
  }

  decided(a: Accommodation | null): void {
    this.deciding.set(null);
    if (!a) return;
    this.outcome.set({ tone: 'ok', text: a.status === 'ACCEPTED' ? `${a.declarationNo} is accepted. ${sqft(a.areaSqft)} at ${a.upin} is taxed as guest accommodation from this half-year.` : `${a.declarationNo} is refused and the owner is told.` });
    this.list.load();
  }

  noted(r: { added: number; matched: number } | null): void {
    this.noting.set(false);
    if (!r) return;
    this.outcome.set({ tone: 'ok', text: r.added ? 'The rooms are noted. They stay in this list until the owner declares them or you clear them.' : 'These rooms were noted before.' });
    this.checks.load();
  }
}
