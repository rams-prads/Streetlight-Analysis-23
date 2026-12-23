import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { Concession } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { ConcessionFormComponent, ConcessionRenewComponent } from './dialogs/concession-form.component';

export function concessionTag(c: Concession): PtxTagText {
  if (c.status !== 'ACTIVE') return { tone: 'neutral', text: c.status === 'EXPIRED' ? 'Ran out' : 'Ended' };
  return c.daysLeft !== null && c.daysLeft <= 60 ? { tone: 'pending', text: 'Ends soon' } : { tone: 'done', text: 'In force' };
}

/** Concessions and scheme reliefs, each with its paper, its last date and its reminders (SRS PTX-FR-015). */
@Component({
  selector: 'app-ptx-concessions',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, ConcessionFormComponent, ConcessionRenewComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Concessions" one="concession" many="concessions" icon="ri-hand-heart-line" [columns]="columns" [choices]="choices" placeholder="Name, paper, property or address"
      emptyText="Give one when an order or a scheme allows it." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Give a concession</button> }
      <ng-container panelFoot>
        @if (canManage && list.panelRow()?.status === 'ACTIVE') {
          <button type="button" class="pj-btn pj-btn-main" (click)="renew()">Renew</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="end()">End it now</button>
        }
      </ng-container>
    </app-ptx-list>
    @if (adding()) { <app-concession-form [upin]="forUpin" (closed)="saved($event)" /> }
    @if (renewing(); as c) { <app-concession-renew [row]="c" (closed)="saved($event)" /> }
  `,
})
export class PtxConcessionsComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  readonly tag = concessionTag;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly adding = signal(false);
  readonly renewing = signal<Concession | null>(null);
  forUpin = '';
  readonly choices: PtxChoice[] = [
    { key: 'status', label: 'State', options: [{ value: 'ACTIVE', label: 'In force' }, { value: 'EXPIRED', label: 'Ran out' }, { value: 'ENDED', label: 'Ended early' }] },
    { key: 'kind', label: 'From', options: [{ value: 'CONCESSION', label: 'An order' }, { value: 'SCHEME', label: 'A scheme' }, { value: 'EXEMPTION', label: 'An exemption' }] },
    { key: 'ending', label: 'Last date', options: [{ value: 'true', label: 'Ends soon' }] },
  ];
  readonly list = ptxList<Concession>(inject(PtxService), '/concessions', this.choices, { status: 'ACTIVE' });
  readonly columns: PtxColumn<Concession>[] = [
    { head: 'Concession', text: (c) => c.name, sub: (c) => c.concessionNo },
    { head: 'Property', text: (c) => c.upin || '', sub: (c) => c.address || '', from: 'md' },
    { head: 'Off the tax', text: (c) => `${c.percent}%`, num: true },
    { head: 'Until', text: (c) => (c.validTo ? dateText(c.validTo) : 'No last date'), sub: (c) => (c.daysLeft === null ? '' : plural(c.daysLeft, 'day') + ' left') },
    { head: 'State', tag: concessionTag },
  ];

  ngOnInit(): void {
    this.forUpin = this.route.snapshot.queryParamMap.get('upin') || '';
    this.adding.set(!!this.forUpin && this.canManage);
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('concession.manage');
  }

  readonly heading = (c: Concession): string => c.name;
  readonly facts = (c: Concession): PjSummaryRow[] => [
    ...fact('Number', c.concessionNo, true), ...placeFacts(c), ...fact('Off the tax', `${c.percent}%`), ...fact('From', c.kindName), ...fact('Scheme application', c.schemeRef, true),
    ...fact('Paper', c.documentRef), ...fact('Valid', `${dateText(c.validFrom)} to ${c.validTo ? dateText(c.validTo) : 'no last date'}`), ...fact('Counts in the tax from', dateText(c.appliesFrom)),
    ...fact('State', c.stateText), ...fact('Note', c.note), ...fact('Given', `${dateText(c.createdAt)}, by ${c.createdBy}`), ...fact('Why it ended', c.endReason),
  ];

  renew(): void {
    this.renewing.set(this.list.panelRow());
    this.list.closePanel();
  }

  async end(): Promise<void> {
    const c = this.list.panelRow()!;
    this.list.closePanel();
    const reason = await this.dialog.prompt({ title: `End ${c.name} for ${c.upin}?`, message: 'The full tax applies again from this half-year. The owner is told.', inputLabel: 'Why it ends', required: true });
    if (!reason) return;
    this.ptx.post<Concession>(`/concessions/${encodeURIComponent(c.concessionNo)}/end`, { reason }).subscribe({
      next: (r) => this.saved(r), error: (e) => this.outcome.set({ tone: 'error', text: `${c.concessionNo} was not ended: ${errorText(e)}` }),
    });
  }

  saved(c: Concession | null): void {
    this.adding.set(false);
    this.renewing.set(null);
    if (!c) return;
    this.outcome.set({ tone: 'ok', text: `${c.name} (${c.concessionNo}) for ${c.upin}: ${c.stateText}.${c.assessmentNo ? ` The tax was worked out again as ${c.assessmentNo}.` : ''}` });
    this.list.load();
  }
}
