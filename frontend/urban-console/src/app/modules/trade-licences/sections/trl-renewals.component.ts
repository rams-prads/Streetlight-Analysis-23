import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TrlAccess, TrlRenewalRow, TrlSeason, TrlWard } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyShort, moneyWhole } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { TrlCounterRenewComponent } from '../dialogs/counter-renew/trl-counter-renew.component';
import { TrlNoticesComponent } from '../dialogs/notices/trl-notices.component';
import { shortDate } from '../trl-utils';

/**
 * Renewals (TRL-T06, T07): every licence ends on 31 March; this lists the trades that have not renewed, largest amount owed
 * first, with the notice each was sent, the renewal at the counter, and what next season looks like.
 */
@Component({
  selector: 'app-trl-renewals',
  standalone: true,
  imports: [RouterLink, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent,
    TagComponent, TrlCounterRenewComponent, TrlNoticesComponent],
  template: `
    @if (season(); as s) {
      <div class="trl-head-row">
        <p class="trl-answer">{{ answer() }}</p>
        @if (canNotify() && s.notRenewed) {
          <button type="button" class="pj-btn pj-btn-main" [disabled]="sentToday()" (click)="noticesOpen.set(true)">
            {{ sentToday() ? 'Notices sent today' : 'Send ' + s.notRenewed.toLocaleString('en-IN') + ' notices' }}</button>
        }
      </div>
    }
    @let r = list;
    <div class="trl-ren">
      <section class="ptx-register" aria-labelledby="trl-ren-h">
        <h2 id="trl-ren-h" class="trl-h">Not renewed for {{ season()?.yearLabel }}</h2>
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search trades not renewed" placeholder="Name, owner, licence number, road or ward" [(query)]="r.search" (search)="r.reload()"
            [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        </div>
        @if (r.filtersOpen()) {
          <div class="ptx-filter-panel" role="group" aria-label="Filters">
            <pj-field label="Ward">
              <select class="pj-input" (change)="r.setFilter('wardId', $any($event.target).value)">
                <option value="" [selected]="!r.filters().wardId">Any ward</option>
                @for (w of wards(); track w.id) { <option [value]="w.id" [selected]="r.filters().wardId === w.id">Ward {{ w.number }}, {{ w.name }}</option> }
              </select>
            </pj-field>
            <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
          </div>
        }
        @if (r.failed()) {
          <pj-error-state heading="We could not load the trades not renewed" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Trades not renewed, {{ r.total() }}</caption>
              <thead><tr><th scope="col">Trade</th><th scope="col" class="pj-col-lg">Ward</th><th scope="col" class="pj-num">Owes now</th><th scope="col">Notice</th>
                @if (canCollect()) { <th scope="col"><span class="pj-sr-only">Actions</span></th> }</tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="8" [columns]="canCollect() ? 5 : 4" [hideFrom]="{ md: [], lg: [1] }"></tbody>
              } @else {
                <tbody>
                  @for (t of r.rows(); track t.id) {
                    <tr class="pj-row">
                      <td><a class="pj-row-link" [routerLink]="['/modules/trl/trades', t.licenceNo]">{{ t.name }}</a><span class="trl-sub">{{ t.owner }}, <span class="pj-mono">{{ t.licenceNo }}</span></span></td>
                      <td class="pj-col-lg trl-nowrap">Ward {{ t.wardNumber }}<span class="trl-sub">{{ t.wardName }}</span></td>
                      <td class="pj-num"><b>{{ money(t.owes) }}</b><span class="trl-sub">{{ money(t.fee) }} + {{ money(t.lateFee) }} late</span></td>
                      <td>@if (t.notice) { <pj-tag tone="pending">Sent {{ shortDate(t.notice.on) }}</pj-tag><span class="trl-sub">by {{ t.notice.channelText }}</span> }
                        @else { <span class="trl-muted">{{ t.hasMobile ? 'By SMS' : 'By post' }}</span> }</td>
                      @if (canCollect()) { <td class="trl-row-actions"><button type="button" class="pj-btn pj-btn-tertiary" (click)="renewing.set(t)">Renew at the counter<span class="pj-sr-only">, {{ t.name }}</span></button></td> }
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) {
              <pj-empty-state icon="ri-check-double-line" [heading]="r.narrowed() ? 'No trade matches' : 'Every licence that ended is renewed'"
                [text]="r.narrowed() ? 'Try a shorter word, or another ward.' : ''" />
            }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="trade not renewed" many="trades not renewed"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
      </section>

      @if (season(); as s) {
        <aside class="trl-card trl-next" aria-labelledby="trl-next-h">
          <h2 id="trl-next-h" class="trl-h">Next season</h2>
          <p class="trl-note">Renewals for {{ s.next.yearLabel }} open on {{ date(s.next.opensOn) }}.</p>
          <ol class="trl-next-steps">
            <li><b>{{ date(s.next.opensOn) }}</b><span>Renewals open, with no late fee until {{ date(s.yearEnds) }}.</span></li>
            @for (st of s.lateSteps; track st.from) { <li><b>From {{ monthDay(st.from) }}</b><span>{{ st.percent }}% more.</span></li> }
          </ol>
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>Licences that end on {{ date(s.yearEnds) }}</dt><dd>{{ s.next.ending.toLocaleString('en-IN') }}</dd></div>
            <div class="pj-summary-row"><dt>Low risk and renewed on time: {{ s.next.autoRenewal ? 'may renew by themselves if the trader asks' : 'could renew by themselves if the city allows it' }}</dt><dd>{{ s.next.lowRiskOnTime.toLocaleString('en-IN') }}</dd></div>
            <div class="pj-summary-row"><dt>No mobile on record: they get a letter instead</dt><dd>{{ s.next.noMobile.toLocaleString('en-IN') }}</dd></div>
          </dl>
          <p class="trl-note">Low-risk licences {{ s.next.autoRenewal ? 'may renew by themselves when the trader asks' : 'do not renew by themselves yet' }}. The Commissioner sets this under Renewals and GST.</p>
        </aside>
      }
    </div>

    <app-trl-notices [open]="noticesOpen()" (closed)="noticesOpen.set(false)" (done)="refresh()" />
    <app-trl-counter-renew [open]="!!renewing()" [licenceNo]="renewing()?.licenceNo ?? ''" [name]="renewing()?.name ?? ''"
      (closed)="renewing.set(null)" (done)="refresh()" />
  `,
})
export class TrlRenewalsComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly season = signal<TrlSeason | null>(null);
  readonly wards = signal<TrlWard[]>([]);
  readonly noticesOpen = signal(false);
  readonly renewing = signal<TrlRenewalRow | null>(null);
  readonly money = moneyWhole;
  readonly date = dateText;
  readonly shortDate = shortDate;
  private wardLabels: Record<string, string> = {};
  readonly list = new PjRegister<TrlRenewalRow, { wardId: string }>((q) => this.trl.get<PjPage<TrlRenewalRow>>('/renewals', q), { wardId: '' },
    { wardId: (v) => this.wardLabels[v] || 'Ward' });

  readonly canNotify = computed(() => this.access().permissions.includes('renewals.notify'));
  readonly canCollect = computed(() => this.access().permissions.includes('counter.collect'));
  readonly sentToday = computed(() => this.season()?.noticesSentOn === this.season()?.today);
  readonly answer = computed(() => {
    const s = this.season();
    if (!s) return '';
    if (!s.notRenewed) return `Every licence that ended on 31 March is renewed for ${s.yearLabel}.`;
    return `${s.notRenewed.toLocaleString('en-IN')} trades have not renewed for ${s.yearLabel}, ${moneyShort(s.owed)} owed` +
      (s.latePercentNow ? ` with the ${s.latePercentNow}% late fee.` : '.');
  });

  ngOnInit(): void {
    this.list.limit.set(20);
    this.refresh();
    this.trl.wards().subscribe((w) => {
      this.wards.set(w);
      this.wardLabels = Object.fromEntries(w.map((x) => [x.id, `Ward ${x.number}, ${x.name}`]));
    });
  }

  refresh(): void {
    this.list.load();
    this.trl.get<TrlSeason>('/renewals/summary').subscribe({ next: (s) => this.season.set(s) });
  }

  /** "1 Apr" from "04-01". */
  monthDay(value: string): string {
    const [m, d] = value.split('-').map(Number);
    return `${d} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]}`;
  }
}
