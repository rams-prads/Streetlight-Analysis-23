import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { TrlAccess, TrlCaseRow } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyWhole } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjTone, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { TrlCasePanelComponent } from '../dialogs/case-panel/trl-case-panel.component';

const VIEWS = [
  { key: 'OPEN', label: 'To be heard' },
  { key: 'DECIDED', label: 'Decided' },
  { key: '', label: 'All' },
] as const;

/**
 * Hearings (TRL-T10, T15): show-cause cases before a licence is suspended or cancelled, and revision petitions against a late
 * fee, earliest hearing first. The licensing officer advises; the Commissioner decides.
 */
@Component({
  selector: 'app-trl-hearings',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent, TrlCasePanelComponent],
  template: `
    <p class="trl-answer">{{ answer() }}</p>
    @let r = list;
    <section class="ptx-register" aria-label="Hearings">
      <div class="trl-quick" role="group" aria-label="Show">
        @for (v of views; track v.key) { <button type="button" [attr.aria-pressed]="view() === v.key" (click)="setView(v.key)">{{ v.label }}</button> }
      </div>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search hearings" placeholder="Case number, trade, licence or owner" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
          [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.failed()) {
        <pj-error-state heading="We could not load the hearings" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Hearings, {{ r.total() }}</caption>
            <thead><tr><th scope="col">Case</th><th scope="col">Trade</th><th scope="col" class="pj-col-md">About</th><th scope="col">Hearing</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="5" [columns]="5" [hideFrom]="{ md: [2], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (c of r.rows(); track c.id) {
                  <tr class="pj-row">
                    <td><button type="button" class="pj-row-link" (click)="open.set(c.caseNo)">{{ c.kindText }}</button><span class="pj-cell-sub">{{ c.caseNo }}</span></td>
                    <td>{{ c.tradeName }}<span class="trl-sub">{{ c.owner }}, <span class="pj-mono">{{ c.licenceNo }}</span></span></td>
                    <td class="pj-col-md">{{ about(c) }}</td>
                    <td class="trl-nowrap"><span class="trl-sub">{{ c.status === 'DECIDED' ? 'Decided' : c.kind === 'REVISION' ? 'To decide by' : 'Hearing on' }}</span>{{ date(c.status === 'DECIDED' ? c.decidedOn : c.hearingOn) }}</td>
                    <td><pj-tag [tone]="tone(c)">{{ state(c) }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-scales-3-line" [heading]="r.narrowed() ? 'No case matches' : view() === 'OPEN' ? 'Nothing to be heard' : 'No cases'"
              [text]="r.narrowed() ? 'Try a shorter word.' : 'A show-cause is raised from a trade\\'s record; a petition comes from the trader.'" />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="case" many="cases"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <app-trl-case-panel [open]="!!open()" [caseNo]="open()" [permissions]="access().permissions" [today]="access().today" (closed)="open.set('')" (changed)="refresh()" />
  `,
})
export class TrlHearingsComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly views = VIEWS;
  readonly view = signal<string>('OPEN');
  readonly open = signal('');
  readonly summary = signal<{ open: number; hearingsThisWeek: number; advised: number } | null>(null);
  readonly date = dateText;
  readonly list = new PjRegister<TrlCaseRow>((q) => this.trl.get<PjPage<TrlCaseRow>>('/cases', { ...q, status: this.view() }), {});

  readonly answer = computed(() => {
    const s = this.summary();
    if (!s) return '';
    if (!s.open) return 'No case waits to be heard.';
    return `${s.open} ${s.open === 1 ? 'case waits' : 'cases wait'} to be heard, ${s.hearingsThisWeek} within a week` +
      (s.advised ? `; ${s.advised} advised and ready for the Commissioner.` : '.');
  });

  ngOnInit(): void {
    this.refresh();
  }

  refresh(): void {
    this.list.load();
    this.trl.get<{ open: number; hearingsThisWeek: number; advised: number }>('/cases/summary').subscribe({ next: (s) => this.summary.set(s) });
  }

  setView(key: string): void {
    this.view.set(key);
    this.list.reload();
  }

  about(c: TrlCaseRow): string {
    if (c.kind === 'SHOW_CAUSE') return c.proposal === 'CANCEL' ? 'Proposal to cancel the licence' : 'Proposal to suspend the licence';
    return `Late fee of ${moneyWhole(c.amount)} for ${c.yearLabel}`;
  }

  state(c: TrlCaseRow): string {
    if (c.status === 'DECIDED') return c.decisionText ?? 'Decided';
    return c.status === 'RECOMMENDED' ? 'Advised' : 'To be heard';
  }

  tone(c: TrlCaseRow): PjTone {
    return c.status === 'DECIDED' ? 'neutral' : c.status === 'RECOMMENDED' ? 'info' : 'pending';
  }
}
