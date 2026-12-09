import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { TrlAccess, TrlDrive, TrlSuspectRow, TrlUnlicensedSummary, TrlWard } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, timeText } from '../../../shared/format/pj-format';
import {
  ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { TrlEvidenceComponent } from '../dialogs/evidence/trl-evidence.component';
import { SOURCE_ICON, errorText, penaltyText } from '../trl-utils';

const VIEWS = [
  { key: 'open', label: 'Open', noun: ['place', 'places'] },
  { key: 'strong', label: 'Three or more agree', noun: ['strong case', 'strong cases'] },
  { key: 'stay', label: 'Rooms and beds', noun: ['place with rooms or beds', 'places with rooms or beds'] },
  { key: 'notice', label: 'Told to apply', noun: ['place told to apply', 'places told to apply'] },
  { key: 'licensed', label: 'Licensed', noun: ['place licensed', 'places licensed'] },
  { key: 'closed', label: 'Closed', noun: ['closed case', 'closed cases'] },
] as const;

/**
 * Unlicensed trades (TRL-T13, T12): places other records say may be trading without a licence, strongest first, with the
 * month's verification drive beside them. Each place opens to its evidence; the licensing officer adds places to the drive
 * and sends it to the inspectors' phones with a random sample of low-risk licences.
 */
@Component({
  selector: 'app-trl-unlicensed',
  standalone: true,
  imports: [IconComponent, ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
    SkeletonRowsComponent, TagComponent, TrlEvidenceComponent],
  template: `
    @if (summary(); as s) {
      <div class="trl-head-row">
        <div>
          <p class="trl-answer">{{ answer() }}</p>
          <p class="trl-note">{{ matchedText() }}</p>
        </div>
        @if (canManage()) { <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="match()">Match the records now</button> }
      </div>
      @if (matchMsg()) { <p class="trl-done" role="status">{{ matchMsg() }}</p> }
      <ul class="trl-sources" aria-label="The records matched">
        @for (x of s.sources; track x.code) {
          <li [title]="x.says"><i aria-hidden="true"><app-icon [name]="icon[x.code]" [size]="16"></app-icon></i>
            <span>{{ x.name }}@if (x.sample) { <span class="trl-sample-tag">{{ x.live ? 'partly sample' : 'sample feed' }}</span> }</span></li>
        }
      </ul>
    }

    @let r = list;
    <div class="trl-ren">
      <section class="ptx-register" aria-labelledby="trl-un-h">
        <h2 id="trl-un-h" class="pj-sr-only">Places</h2>
        <div class="trl-quick" role="group" aria-label="Show">
          @for (v of views; track v.key) { <button type="button" [attr.aria-pressed]="view() === v.key" (click)="setView(v.key)">{{ v.label }}</button> }
        </div>
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search places" placeholder="Door number, road, ward, board or case" [(query)]="r.search" (search)="r.reload()"
            [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
        </div>
        @if (r.filtersOpen()) {
          <div class="ptx-filter-panel" role="group" aria-label="Filters">
            <pj-field label="Ward">
              <select class="pj-input" (change)="r.setFilter('wardId', $any($event.target).value)">
                <option value="" [selected]="!r.filters().wardId">Any ward</option>
                @for (w of wards(); track w.id) { <option [value]="w.id" [selected]="r.filters().wardId === w.id">Ward {{ w.number }}, {{ w.name }}</option> }
              </select>
            </pj-field>
            <pj-field label="Record">
              <select class="pj-input" (change)="r.setFilter('source', $any($event.target).value)">
                <option value="" [selected]="!r.filters().source">Any record</option>
                @for (x of summary()?.sources ?? []; track x.code) { <option [value]="x.code" [selected]="r.filters().source === x.code">{{ x.name }}</option> }
              </select>
            </pj-field>
            <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
          </div>
        }
        @if (r.failed()) {
          <pj-error-state heading="We could not load the places" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Places that may be unlicensed, {{ r.total() }}</caption>
              <thead><tr><th scope="col">Place</th><th scope="col" class="pj-col-md">Looks like</th><th scope="col">Records that agree</th>
                <th scope="col"><span class="pj-sr-only">Drive</span></th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="8" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (x of r.rows(); track x.ref) {
                    <tr class="pj-row">
                      <td><button type="button" class="pj-row-link" (click)="openRef.set(x.ref)">{{ placeText(x) }}</button>
                        <span class="trl-sub">Ward {{ x.ward?.number }}, {{ x.ward?.name }}</span></td>
                      <td class="pj-col-md">{{ x.looksLike || 'Not known yet' }}<span class="trl-sub">{{ x.signText ? 'Board says “' + x.signText + '”' : 'No board seen' }}</span></td>
                      <td>
                        <span class="trl-src" role="img" [attr.aria-label]="x.score + ' of 5 records agree: ' + agreeing(x)">
                          @for (c of codes(); track c) { <i [class.on]="x.sources.includes(c)" aria-hidden="true"><app-icon [name]="icon[c]" [size]="15"></app-icon></i> }
                        </span>
                        <span [class]="'trl-strength ' + x.strength">{{ strengthText(x) }}, {{ x.score }} of 5</span>
                      </td>
                      <td class="trl-row-actions">
                        @if (canManage() && x.status === 'NEW' && drive()?.status !== 'SENT') {
                          <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-pressed]="x.inDrive" [disabled]="busy()" (click)="toggle(x)">
                            {{ x.inDrive ? 'In the drive' : 'Add to drive' }}<span class="pj-sr-only">, {{ placeText(x) }}</span></button>
                        } @else if (x.status !== 'NEW') {
                          <pj-tag [tone]="x.status === 'NOTICE' ? 'pending' : x.status === 'LICENSED' ? 'done' : x.status === 'IN_DRIVE' ? 'info' : 'neutral'">{{ x.statusText }}</pj-tag>
                          @if (x.status === 'NOTICE' && x.replyBy) { <span class="trl-sub">by {{ date(x.replyBy) }}</span> }
                        }
                      </td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) {
              <pj-empty-state icon="ri-search-eye-line" [heading]="r.narrowed() ? 'No place matches' : 'No places here'"
                [text]="r.narrowed() ? 'Try a shorter word, or another ward.' : ''" />
            }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="noun()[0]" [many]="noun()[1]"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
      </section>

      @if (drive(); as d) {
        <aside class="trl-card trl-next trl-drive" aria-labelledby="trl-drive-h">
          <h2 id="trl-drive-h" class="trl-h">{{ d.monthLabel }} drive</h2>
          @if (d.status === 'SENT') {
            <p class="trl-note">Sent {{ date(d.sentOn) }}, due by {{ date(d.dueOn) }}: {{ d.places }} {{ d.places === 1 ? 'place' : 'places' }}
              and {{ d.sampleSize }} licences picked at random.</p>
            <div class="trl-drive-bar" role="img" [attr.aria-label]="(d.done ?? 0) + ' of ' + (d.visits ?? 0) + ' visits made'">
              <i [style.width.%]="d.visits ? ((d.done ?? 0) / d.visits) * 100 : 0"></i></div>
            <dl class="pj-summary">
              <div class="pj-summary-row"><dt>Visits made</dt><dd>{{ d.done }} of {{ d.visits }}</dd></div>
              <div class="pj-summary-row"><dt>Found trading, told to apply</dt><dd>{{ d.trading }}</dd></div>
              <div class="pj-summary-row"><dt>No trade, closed</dt><dd>{{ d.closed }}</dd></div>
              <div class="pj-summary-row"><dt>Licences with findings</dt><dd>{{ d.findings }}</dd></div>
            </dl>
          } @else {
            <p class="trl-note">Inspectors visit each place, and either it applies with a one-time penalty ({{ penalty() }}) or the case closes.
              {{ d.sampleSize }} low-risk licences are picked at random as well.</p>
            <dl class="pj-summary">
              @for (p of d.byInspector; track p.name) { <div class="pj-summary-row"><dt>{{ p.name }}</dt><dd>{{ p.visits }} {{ p.visits === 1 ? 'place' : 'places' }}</dd></div> }
              <div class="pj-summary-row"><dt><b>In all</b></dt><dd>{{ d.places }} {{ d.places === 1 ? 'place' : 'places' }}</dd></div>
            </dl>
            @if (canManage()) {
              <button type="button" class="pj-btn pj-btn-main trl-wide-btn" [disabled]="busy() || !d.places" (click)="send()">Send to the inspectors</button>
              @if (!d.places) { <p class="trl-note">Add places from the list first.</p> }
            }
          }
          @if (sentMsg() && d.status === 'SENT') {
            <pj-confirmation heading="Sent to the field" refLabel="Drive" [reference]="d.driveNo || ''"><p>{{ sentMsg() }}</p></pj-confirmation>
          }
          @if (driveProblem()) { <p class="trl-problem" role="alert">{{ driveProblem() }}</p> }
          @if (last(); as l) {
            <p class="trl-note trl-last-drive">{{ l.monthLabel }}: {{ l.done }} of {{ l.visits }} visits made; {{ l.trading }} found trading, {{ l.closed }} closed,
              {{ l.findings }} {{ l.findings === 1 ? 'licence' : 'licences' }} with findings.</p>
          }
        </aside>
      }
    </div>

    <app-trl-evidence [open]="!!openRef()" [caseRef]="openRef()" [permissions]="access().permissions" (closed)="openRef.set('')" (changed)="refresh()" />
  `,
})
export class TrlUnlicensedComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly views = VIEWS;
  readonly view = signal<string>('open');
  readonly openRef = signal('');
  readonly summary = signal<TrlUnlicensedSummary | null>(null);
  readonly drive = signal<TrlDrive | null>(null);
  readonly last = signal<TrlDrive | null>(null);
  readonly wards = signal<TrlWard[]>([]);
  readonly busy = signal(false);
  readonly matchMsg = signal('');
  readonly sentMsg = signal('');
  readonly driveProblem = signal('');
  readonly icon = SOURCE_ICON;
  readonly date = dateText;
  private wardLabels: Record<string, string> = {};
  private route = inject(ActivatedRoute);
  private sourceLabels: Record<string, string> = {};
  readonly list = new PjRegister<TrlSuspectRow, { wardId: string; source: string }>(
    (q) => this.trl.get<PjPage<TrlSuspectRow>>('/unlicensed', { ...q, show: this.view() }),
    { wardId: '', source: '' },
    { wardId: (v) => this.wardLabels[v] || 'Ward', source: (v) => this.sourceLabels[v] || v },
  );

  readonly canManage = computed(() => this.access().permissions.includes('unlicensed.manage'));
  readonly codes = computed(() => (this.summary()?.sources ?? []).map((x) => x.code));
  readonly noun = computed(() => (VIEWS.find((v) => v.key === this.view())?.noun ?? VIEWS[0].noun) as readonly [string, string]);
  readonly penalty = computed(() => penaltyText(this.summary()?.penaltySteps ?? []));
  readonly answer = computed(() => {
    const s = this.summary();
    if (!s) return '';
    if (!s.open) return 'No place is known to be trading without a licence.';
    return `${s.open.toLocaleString('en-IN')} places may be trading without a licence; in ${s.strong} of them ${s.strongAt} or more records agree. ` +
      `${s.foundLast30} were found in the last 30 days.`;
  });
  readonly matchedText = computed(() => {
    const s = this.summary();
    if (!s) return '';
    const when = s.matchedAt ? `Last matched ${dateText(s.matchedAt)} at ${timeText(s.matchedAt)}.` : 'Not matched yet.';
    return `Property tax use, power connections, survey photos, complaints and booking sites are matched every night. ${when}`;
  });

  ngOnInit(): void {
    // a ward's panel in Reports opens the list narrowed to that ward: ?wardId=
    const wardId = this.route.snapshot.queryParamMap.get('wardId');
    if (wardId) this.list.filters.update((f) => ({ ...f, wardId }));
    this.trl.wards().subscribe((w) => {
      this.wards.set(w);
      this.wardLabels = Object.fromEntries(w.map((x) => [x.id, `Ward ${x.number}, ${x.name}`]));
      this.list.filters.update((f) => ({ ...f }));
    });
    this.refresh();
  }

  refresh(): void {
    this.list.load();
    this.trl.get<TrlUnlicensedSummary>('/unlicensed/summary').subscribe({
      next: (s) => {
        this.summary.set(s);
        this.sourceLabels = Object.fromEntries(s.sources.map((x) => [x.code, x.name]));
      },
    });
    this.trl.get<TrlDrive>('/drives/current').subscribe({ next: (d) => this.drive.set(d) });
    this.trl.get<PjPage<TrlDrive>>('/drives', { limit: 2 }).subscribe({
      next: (p) => this.last.set(p.items.find((d) => d.month !== this.drive()?.month) ?? null),
    });
  }

  setView(key: string): void {
    this.view.set(key);
    this.list.skip.set(0);
    this.list.reload();
  }

  placeText(x: TrlSuspectRow): string {
    return [x.door, x.road].filter(Boolean).join(', ') || x.ref;
  }

  agreeing(x: TrlSuspectRow): string {
    return x.sources.map((c) => this.sourceLabels[c] || c).join(', ');
  }

  strengthText(x: TrlSuspectRow): string {
    return { STRONG: 'Strong', LIKELY: 'Likely', WEAK: 'Weak' }[x.strength];
  }

  toggle(x: TrlSuspectRow): void {
    this.busy.set(true);
    this.driveProblem.set('');
    this.trl.post<TrlDrive>('/drives/current/places', { ref: x.ref, add: !x.inDrive }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.drive.set(d);
        this.list.rows.update((rows) => rows.map((y) => (y.ref === x.ref ? { ...y, inDrive: !x.inDrive } : y)));
      },
      error: (e) => {
        this.busy.set(false);
        this.driveProblem.set(errorText(e));
      },
    });
  }

  send(): void {
    this.busy.set(true);
    this.driveProblem.set('');
    this.trl.post<TrlDrive>('/drives/current/send').subscribe({
      next: (d) => {
        this.busy.set(false);
        this.drive.set(d);
        this.sentMsg.set(d.message ?? '');
        this.list.load();
        this.trl.get<TrlUnlicensedSummary>('/unlicensed/summary').subscribe({ next: (s) => this.summary.set(s) });
      },
      error: (e) => {
        this.busy.set(false);
        this.driveProblem.set(errorText(e));
      },
    });
  }

  match(): void {
    this.busy.set(true);
    this.matchMsg.set('');
    this.trl.post<{ message: string }>('/unlicensed/match').subscribe({
      next: (r) => {
        this.busy.set(false);
        this.matchMsg.set(r.message);
        this.refresh();
      },
      error: (e) => {
        this.busy.set(false);
        this.matchMsg.set(errorText(e));
      },
    });
  }
}
