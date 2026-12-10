import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlRelocation, TrlVendAction, TrlVendDispute, TrlVendingSummary, TrlZone } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjTone, SkeletonRowsComponent, TagComponent,
} from '../../../../shared/ui';
import { TrlRelocationComponent } from '../../dialogs/relocation/trl-relocation.component';
import { TrlVendActionComponent } from '../../dialogs/vend-action/trl-vend-action.component';
import { TrlVendPayComponent } from '../../dialogs/vend-pay/trl-vend-pay.component';
import { shortDate } from '../../trl-utils';

const VIEWS = [
  { key: 'recent', label: 'Last 30 days', noun: ['record', 'records'] },
  { key: 'fines', label: 'Fines not paid', noun: ['fine not paid', 'fines not paid'] },
  { key: 'goods', label: 'Goods held', noun: ['seizure with goods held', 'seizures with goods held'] },
  { key: 'all', label: 'All', noun: ['record', 'records'] },
] as const;

/**
 * Enforcement (TRL-T26): warnings, fines and seized goods, with fines taken at the counter and goods given back; vendors being
 * moved between zones, with the days left of their notice; and the appeals before the grievance and dispute committee.
 */
@Component({
  selector: 'app-trl-vend-enforce',
  standalone: true,
  imports: [IconComponent, EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlVendActionComponent, TrlVendPayComponent, TrlRelocationComponent],
  template: `
    @let r = list;
    <div class="trl-ren">
      <section class="ptx-register" aria-labelledby="trl-acts-h">
        <div class="trl-card-head">
          <h2 id="trl-acts-h" class="trl-h">Warnings, fines and seizures</h2>
          @if (canEnforce()) { <button type="button" class="pj-btn pj-btn-main" (click)="recording.set(true)">Record an action</button> }
        </div>
        @if (done()) { <p class="trl-done" role="status">{{ done() }}</p> }
        <div class="trl-quick" role="group" aria-label="Show">
          @for (v of views; track v.key) { <button type="button" [attr.aria-pressed]="view() === v.key" (click)="setView(v.key)">{{ v.label }}</button> }
        </div>
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search records" placeholder="Vendor, place, reason or record number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
            [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        </div>
        @if (r.failed()) {
          <pj-error-state heading="We could not load the records" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Warnings, fines and seizures, {{ r.total() }}</caption>
              <thead><tr><th scope="col">Day</th><th scope="col">Vendor</th><th scope="col" class="pj-col-md">What happened</th><th scope="col">State</th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="6" [columns]="4" [hideFrom]="{ md: [2], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (a of r.rows(); track a.refNo) {
                    <tr>
                      <td class="trl-nowrap">{{ shortDate(a.on) }}<span class="trl-sub pj-mono">{{ a.refNo }}</span></td>
                      <td>{{ a.vendorName }}<span class="trl-sub">{{ a.vendorNo || a.vendorStatus }}</span></td>
                      <td class="pj-col-md">{{ whatText(a) }}<span class="trl-sub">{{ a.place }}@if (a.items.length) {; {{ a.items.join(', ').toLowerCase() }}}</span></td>
                      <td class="trl-row-actions trl-state">
                        <pj-tag [tone]="tone(a)">{{ stateText(a) }}</pj-tag>
                        @if (a.kind === 'FINE' && a.status === 'DUE' && canCollect()) {
                          <button type="button" class="pj-btn pj-btn-tertiary" (click)="paying.set(a)">Take the fine<span class="pj-sr-only">, {{ a.vendorName }}</span></button>
                        }
                        @if (a.kind === 'SEIZURE' && a.status === 'HELD' && canEnforce()) {
                          <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="busy()" (click)="giveBack(a)">Return the goods<span class="pj-sr-only">, {{ a.vendorName }}</span></button>
                        }
                      </td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-scales-3-line" [heading]="r.narrowed() ? 'No record matches' : emptyHeading()" /> }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="noun()[0]" [many]="noun()[1]"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
          <p class="trl-note">Goods that spoil, like fruit and vegetables, go back the same day; other goods within {{ returnDays() }} working days. A vendor can appeal
            any fine, seizure or move to the grievance and dispute committee within {{ appealDays() }} days.</p>
        }
      </section>

      <aside class="trl-record-side">
        @for (m of moves(); track m.id) {
          <section class="trl-card trl-next" [attr.aria-label]="'Moving the ' + m.from + ' vendors'">
            <h2 class="trl-h">Moving the {{ m.from }} vendors</h2>
            <p class="trl-note">To {{ m.to }}. Notice given {{ date(m.noticeOn) }}; they move by {{ date(m.moveBy) }}.</p>
            <div [class]="'trl-limit ' + (daysLeft(m) <= 7 ? 'late' : 'soon')">
              <app-icon name="ri-time-line" [size]="20"></app-icon>
              <span [class]="'trl-clockbar ' + (daysLeft(m) <= 7 ? 'late' : 'soon')" aria-hidden="true"><i [style.width.%]="usedShare(m) * 100"></i></span>
              <span><b>{{ daysLeft(m) > 0 ? daysLeft(m) + ' days left' : 'Notice over' }}</b> of {{ noticeDays(m) }}</span>
            </div>
            <dl class="pj-summary">
              <div class="pj-summary-row"><dt>Moved to {{ m.to }}</dt><dd>{{ movedCount(m) }}</dd></div>
              <div class="pj-summary-row"><dt>Still to move</dt><dd>{{ m.vendors.length - movedCount(m) }}</dd></div>
            </dl>
            <button type="button" class="pj-btn pj-btn-secondary trl-wide-btn" (click)="move.set(m)">See who has moved</button>
          </section>
        }
        <section class="trl-card" aria-labelledby="trl-disp-h">
          <h2 id="trl-disp-h" class="trl-h">Appeals</h2>
          <ul class="trl-events">
            @for (d of disputes(); track d.vendorName + d.filedOn) {
              <li><time [attr.datetime]="d.filedOn">{{ date(d.filedOn) }}</time><span><b>{{ d.vendorName }}</b>: {{ d.about }}.
                <span class="trl-sub">{{ d.statusText }}{{ d.caseRef ? ', ' + d.caseRef : '' }}</span></span></li>
            } @empty { <li>No appeals.</li> }
          </ul>
        </section>
      </aside>
    </div>

    <app-trl-vend-action [open]="recording()" [zones]="zones()" [start]="start()" (closed)="recording.set(false)" (saved)="refresh(); changed.emit()" />
    <app-trl-vend-pay [open]="!!paying()" [action]="paying()" (closed)="paying.set(null)" (paid)="refresh(); changed.emit()" />
    <app-trl-relocation [open]="!!move()" [relocation]="move()" [permissions]="access().permissions" (closed)="move.set(null); loadMoves()" (changed)="changed.emit()" />
  `,
})
export class TrlVendEnforceComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly summary = input.required<TrlVendingSummary>();
  /** Set when the City Map asks to record an action where the officer stands. */
  readonly start = input<{ lat: number; lng: number; vendor: string } | null>(null);
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly views = VIEWS;
  readonly view = signal<string>('recent');
  readonly recording = signal(false);
  readonly paying = signal<TrlVendAction | null>(null);
  readonly move = signal<TrlRelocation | null>(null);
  readonly moves = signal<TrlRelocation[]>([]);
  readonly disputes = signal<TrlVendDispute[]>([]);
  readonly zones = signal<TrlZone[]>([]);
  readonly returnDays = signal(2);
  readonly appealDays = signal(30);
  readonly busy = signal(false);
  readonly done = signal('');
  readonly date = dateText;
  readonly shortDate = shortDate;
  readonly list = new PjRegister<TrlVendAction>((q) => this.trl.get<PjPage<TrlVendAction>>('/vending/actions', { ...q, show: this.view() }), {});

  readonly canEnforce = computed(() => this.access().permissions.includes('vending.enforce'));
  readonly canCollect = computed(() => this.access().permissions.includes('counter.collect'));
  readonly noun = computed(() => (VIEWS.find((v) => v.key === this.view())?.noun ?? VIEWS[0].noun) as readonly [string, string]);
  readonly emptyHeading = computed(() => ({ recent: 'Nothing in the last 30 days', fines: 'Every fine is paid', goods: 'No goods held', all: 'No records yet' })[this.view()] ?? 'No records');

  ngOnInit(): void {
    if (this.start() && this.canEnforce()) this.recording.set(true);
    this.refresh();
    this.loadMoves();
    this.trl.get<PjPage<TrlVendDispute>>('/vending/disputes', { limit: 10 }).subscribe({ next: (p) => this.disputes.set(p.items) });
    this.trl.get<PjPage<TrlZone>>('/vending/zones', { limit: 100 }).subscribe({ next: (p) => this.zones.set(p.items) });
    this.trl.get<{ returnWorkingDays: number; appealDays: number }>('/vending/fines').subscribe({
      next: (f) => {
        this.returnDays.set(f.returnWorkingDays);
        this.appealDays.set(f.appealDays);
      },
    });
  }

  refresh(): void {
    this.list.load();
  }

  loadMoves(): void {
    this.trl.get<PjPage<TrlRelocation>>('/vending/relocations', { limit: 5 }).subscribe({ next: (p) => this.moves.set(p.items) });
  }

  setView(key: string): void {
    this.view.set(key);
    this.list.skip.set(0);
    this.list.reload();
  }

  whatText(a: TrlVendAction): string {
    if (a.kind === 'FINE') return `Fined ${moneyWhole(a.amount)}: ${a.reason.toLowerCase()}`;
    if (a.kind === 'SEIZURE') return `Goods seized: ${a.reason.toLowerCase()}`;
    return `Written warning: ${a.reason.toLowerCase()}`;
  }

  stateText(a: TrlVendAction): string {
    switch (a.status) {
      case 'DUE': return 'Not paid';
      case 'PAID': return 'Paid';
      case 'WAIVED': return 'Waived';
      case 'HELD': return a.returnBy && a.returnBy < this.summary().today ? 'Return overdue' : `In the store to ${shortDate(a.returnBy ?? a.on)}`;
      case 'RETURNED': return `Returned ${shortDate(a.closedOn ?? a.on)}`;
      default: return 'Warning';
    }
  }

  tone(a: TrlVendAction): PjTone {
    if (a.status === 'PAID' || a.status === 'RETURNED') return 'done';
    if (a.status === 'DUE') return 'problem';
    if (a.status === 'HELD') return a.returnBy && a.returnBy < this.summary().today ? 'problem' : 'pending';
    return 'neutral';
  }

  giveBack(a: TrlVendAction): void {
    this.busy.set(true);
    this.done.set('');
    this.trl.post<{ message: string }>(`/vending/actions/${encodeURIComponent(a.refNo)}/return`).subscribe({
      next: (res) => {
        this.busy.set(false);
        this.done.set(res.message);
        this.refresh();
        this.changed.emit();
      },
      error: () => this.busy.set(false),
    });
  }

  private days(from: string, to: string): number {
    return Math.round((Date.parse(to) - Date.parse(from)) / 864e5);
  }

  noticeDays(m: TrlRelocation): number {
    return this.days(m.noticeOn, m.moveBy);
  }

  daysLeft(m: TrlRelocation): number {
    return this.days(this.summary().today, m.moveBy);
  }

  usedShare(m: TrlRelocation): number {
    return Math.min(1, Math.max(0, this.days(m.noticeOn, this.summary().today) / Math.max(1, this.noticeDays(m))));
  }

  movedCount(m: TrlRelocation): number {
    return m.vendors.filter((v) => v.movedOn).length;
  }
}
