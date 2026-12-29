import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlApplicationRow, TrlMyLicence } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjTone, SkeletonRowsComponent, TagComponent } from '../../../shared/ui';
import { TrlCertificatePanelComponent } from '../dialogs/certificate-panel/trl-certificate-panel.component';
import { TrlClaimComponent } from '../dialogs/claim/trl-claim.component';
import { TrlGstComponent } from '../dialogs/gst/trl-gst.component';
import { TrlMyApplicationComponent } from '../dialogs/my-application/trl-my-application.component';
import { TrlPayPanelComponent } from '../dialogs/pay-panel/trl-pay-panel.component';
import { TrlRenewComponent } from '../dialogs/renew/trl-renew.component';
import { TrlChangeComponent } from '../dialogs/change/trl-change.component';
import { TrlPetitionComponent } from '../dialogs/petition/trl-petition.component';
import { TrlAutoComponent } from '../dialogs/auto/trl-auto.component';
import { rupees } from '../shared/trl-total.component';
import { appStatusOf, clockText, statusOf } from '../trl-utils';

/** The box on a card that says how it stands and what happens next, coloured by that. */
interface NextStep {
  tone: 'problem' | 'pending' | 'info' | 'done' | 'neutral';
  icon: string;
  title: string;
  text?: string;
}

interface TrackStep {
  label: string;
  icon: string;
  state: 'done' | 'now' | 'todo';
}

/**
 * My licences, the trader's home (TRL-T01, T19), laid out like the Fire NOC applicant's page: a hero with the two ways in,
 * then one card per licence and per open application, each saying how it stands and the one thing to press. Cards that need
 * the trader come first. Decided applications stay in a table underneath, and how licensing works closes the page.
 */
@Component({
  selector: 'app-trl-my',
  standalone: true,
  imports: [IconComponent, EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlCertificatePanelComponent, TrlClaimComponent, TrlMyApplicationComponent, TrlPayPanelComponent, TrlRenewComponent, TrlChangeComponent,
    TrlPetitionComponent, TrlGstComponent, TrlAutoComponent],
  template: `
    <section class="trl-me-hero" aria-labelledby="trl-me-title">
      <div class="trl-me-hero-text">
        <span class="trl-me-kicker"><app-icon name="ri-store-2-line" [size]="18"></app-icon> Trade licence</span>
        <h1 id="trl-me-title">Your trade licences</h1>
        <p>Apply, renew and show your licence, all in one place.</p>
        @if (counts(); as c) {
          <ul class="trl-me-counts" aria-label="At a glance">
            <li>{{ c.total }} {{ c.total === 1 ? 'licence' : 'licences' }}</li>
            @if (c.inForce) { <li><i class="ok" aria-hidden="true"></i>{{ c.inForce }} in force</li> }
            @if (c.toRenew) { <li><i class="bad" aria-hidden="true"></i>{{ c.toRenew }} to renew</li> }
            @if (c.toPay) { <li><i class="due" aria-hidden="true"></i>{{ c.toPay }} {{ c.toPay === 1 ? 'fee' : 'fees' }} to pay</li> }
          </ul>
        }
      </div>
      <div class="trl-me-hero-acts">
        <button type="button" class="pj-btn trl-btn-light trl-big" (click)="navigate.emit('apply')"><app-icon name="ri-add-line" [size]="20"></app-icon> Apply for a licence</button>
        <button type="button" class="pj-btn trl-btn-ghost trl-big" (click)="claimOpen.set(true)"><app-icon name="ri-links-line" [size]="20"></app-icon> Add one you hold</button>
      </div>
    </section>

    @if (done()) { <p class="trl-done trl-me-alert" role="status">{{ done() }}</p> }

    @if (open().length) {
      <section class="trl-me-sect" aria-labelledby="trl-open-h">
        <h2 id="trl-open-h">Applications in progress</h2>
        <div class="trl-me-grid">
          @for (x of open(); track x.id) {
            <article class="trl-me-card" [attr.aria-labelledby]="'ap-' + x.id">
              <header class="trl-me-head">
                <div><h3 [id]="'ap-' + x.id">{{ x.title }}</h3><span class="trl-me-sub">{{ x.kindText }}</span></div>
                <pj-tag [tone]="appStatus(x).tone">{{ appStatus(x).text }}</pj-tag>
              </header>
              <ol class="trl-track" aria-label="Progress">
                @for (s of appTrack(x); track s.label) {
                  <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'">
                    <span class="trl-track-dot" aria-hidden="true"><app-icon [name]="s.state === 'done' ? 'ri-check-line' : s.icon" [size]="16"></app-icon></span>
                    <span class="trl-track-label">{{ s.label }}</span>
                  </li>
                }
              </ol>
              @let n = appNext(x);
              <div [class]="'trl-me-next tone-' + n.tone">
                <app-icon [name]="n.icon" [size]="22"></app-icon>
                <div><strong>{{ n.title }}</strong>@if (n.text) { <span>{{ n.text }}</span> }</div>
              </div>
              <div class="trl-me-acts">
                @if (x.status === 'PAYMENT_DUE') {
                  <button type="button" class="pj-btn pj-btn-main trl-big" (click)="payNo.set(x.applicationNo)"><app-icon name="ri-secure-payment-line" [size]="20"></app-icon> Pay {{ money(x.toPay ?? x.fee) }}</button>
                  <button type="button" class="pj-btn pj-btn-secondary trl-big" (click)="openApp.set(x.applicationNo)">See the application</button>
                } @else if (x.status === 'RETURNED') {
                  <button type="button" class="pj-btn pj-btn-main trl-big" (click)="openApp.set(x.applicationNo)"><app-icon name="ri-reply-line" [size]="20"></app-icon> Read the note and answer</button>
                } @else {
                  <button type="button" class="pj-btn pj-btn-secondary trl-big" (click)="openApp.set(x.applicationNo)">See the application</button>
                }
                <span class="trl-me-ref pj-mono">{{ x.applicationNo }}</span>
              </div>
            </article>
          }
        </div>
      </section>
    }

    <section class="trl-me-sect" aria-labelledby="trl-lic-h">
      <h2 id="trl-lic-h">Your licences</h2>
      @let l = licences;
      @if (l.failed()) {
        <pj-error-state heading="We could not load your licences" (retry)="l.load()" />
      } @else {
        @if (l.total() > 3 || l.narrowed()) {
          <pj-filter-bar searchLabel="Search your licences" placeholder="Name or licence number" [(query)]="l.search" (search)="l.reload()" [showFilters]="false" />
        }
        @if (l.loading() && !l.rows().length) {
          <div class="trl-me-grid"><div class="trl-me-card trl-me-ghost"></div><div class="trl-me-card trl-me-ghost"></div></div>
        } @else if (!l.rows().length) {
          @if (l.narrowed()) {
            <pj-empty-state icon="ri-store-2-line" heading="No licence matches" text="Try a shorter word." />
          } @else {
            <div class="trl-me-empty">
              <span class="trl-me-empty-icon"><app-icon name="ri-store-2-line" [size]="32"></app-icon></span>
              <h3>No licences yet</h3>
              <p>A trade licence lets you run a shop or business in the city. Most shops get theirs the moment they pay.</p>
              <div class="trl-me-acts">
                <button type="button" class="pj-btn pj-btn-main trl-big" (click)="navigate.emit('apply')">Apply for a licence</button>
                <button type="button" class="pj-btn pj-btn-secondary trl-big" (click)="claimOpen.set(true)">Add a licence you hold</button>
              </div>
            </div>
          }
        } @else {
          <div class="trl-me-grid" [attr.aria-busy]="l.loading()">
            @for (x of ordered(); track x.id) {
              <article class="trl-me-card" [class.needs]="x.renewal.canRenew && x.status === 'NOT_RENEWED'" [attr.aria-labelledby]="'lc-' + x.id">
                <header class="trl-me-head">
                  <div><h3 [id]="'lc-' + x.id">{{ x.name }}</h3><span class="trl-me-sub">{{ x.trade }} · {{ x.place }}</span></div>
                  <pj-tag [tone]="tone(x)">{{ stateText(x) }}</pj-tag>
                </header>

                <dl class="trl-me-facts">
                  <div><dt>Licence</dt><dd class="pj-mono">{{ x.licenceNo }}</dd></div>
                  <div><dt>{{ x.status === 'IN_FORCE' || x.status === 'SUSPENDED' ? 'Valid to' : 'Ended' }}</dt><dd>{{ x.validTo ? date(x.validTo) : '—' }}</dd></div>
                  <div><dt>{{ x.yearLabel }}</dt><dd>{{ x.paid ? money(x.paid) + ' paid' : 'Not paid' }}</dd></div>
                </dl>

                @let n = licNext(x);
                <div [class]="'trl-me-next tone-' + n.tone">
                  <app-icon [name]="n.icon" [size]="22"></app-icon>
                  <div><strong>{{ n.title }}</strong>@if (n.text) { <span>{{ n.text }}</span> }</div>
                </div>

                <div class="trl-me-acts">
                  @if (x.renewal.canRenew) {
                    <button type="button" class="pj-btn pj-btn-main trl-big" (click)="openRenew(x.licenceNo)"><app-icon name="ri-refresh-line" [size]="20"></app-icon> Renew for {{ money(x.renewal.total ?? 0) }}</button>
                  }
                  @if (x.status === 'IN_FORCE') {
                    <button type="button" class="pj-btn trl-big" [class.pj-btn-main]="!x.renewal.canRenew" [class.pj-btn-secondary]="x.renewal.canRenew" (click)="certNo.set(x.licenceNo)">
                      <app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> View the licence</button>
                    @if (!x.openChange) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="changeOf.set(x)">Change, move or close</button> }
                  }
                </div>

                @if (x.status !== 'CLOSED' && x.status !== 'CANCELLED') {
                  <footer class="trl-me-foot">
                    @if (x.auto.on) {
                      <span>Renews by itself <button type="button" class="pj-link" (click)="autoOf.set(x)">Change<span class="pj-sr-only"> how {{ x.name }} renews</span></button></span>
                    } @else if (x.auto.offered) {
                      <span>Renewed by hand <button type="button" class="pj-link" (click)="autoOf.set(x)">Let it renew by itself<span class="pj-sr-only">, {{ x.name }}</span></button></span>
                    }
                    @if (x.paidAhead.length) { <span>Paid ahead to {{ x.paidAhead[x.paidAhead.length - 1].yearLabel }}</span> }
                    <span>GST
                      @if (x.gstin) { <span class="pj-mono">{{ x.gstin }}</span> <button type="button" class="pj-link" (click)="gstOf.set(x)">Change<span class="pj-sr-only"> the GST number of {{ x.name }}</span></button> }
                      @else { not given <button type="button" class="pj-link" (click)="gstOf.set(x)">Add it<span class="pj-sr-only"> for {{ x.name }}</span></button> }
                    </span>
                    @if (x.lateFee > 0 && !x.petition) {
                      <span>Late fee {{ money(x.lateFee) }} paid <button type="button" class="pj-link" (click)="petitionOf.set(x)">Ask for it back<span class="pj-sr-only">, the late fee of {{ x.name }}</span></button></span>
                    }
                  </footer>
                }
              </article>
            }
          </div>
          @if (l.total() > l.limit()) {
            <pj-pagination [loading]="l.loading()" [total]="l.total()" [skip]="l.skip()" [limit]="l.limit()" one="licence" many="licences"
              (skipChange)="l.setSkip($event)" (limitChange)="l.setLimit($event)" />
          }
        }
      }
    </section>

    @let a = apps;
    @if (a.total() || a.narrowed() || a.failed()) {
      <section class="trl-me-sect" aria-labelledby="trl-apps-h">
        <h2 id="trl-apps-h">Past applications</h2>
        <pj-filter-bar searchLabel="Search your past applications" placeholder="Name or application number" [(query)]="a.search" (search)="a.reload()" [showFilters]="false"
          [updatedAt]="a.loadedAt()" (refresh)="a.load()" />
        @if (a.failed()) {
          <pj-error-state heading="We could not load your applications" (retry)="a.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="a.loading()">
              <caption class="pj-sr-only">Your past applications</caption>
              <thead><tr><th scope="col">Application</th><th scope="col" class="pj-col-md">Sent</th><th scope="col">How it ended</th><th scope="col" class="pj-num">Fee</th></tr></thead>
              @if (a.loading()) {
                <tbody pjSkeletonRows [rows]="3" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (x of a.rows(); track x.id) {
                    <tr class="pj-row">
                      <td><button type="button" class="pj-row-link" (click)="openApp.set(x.applicationNo)">{{ x.title }}</button><span class="trl-sub">{{ x.kindText }}, <span class="pj-mono">{{ x.applicationNo }}</span></span></td>
                      <td class="pj-col-md trl-nowrap">{{ date(x.receivedOn) }}</td>
                      <td><pj-tag [tone]="appStatus(x).tone">{{ appStatus(x).text }}</pj-tag>@if (x.licenceNo) { <span class="trl-sub pj-mono">{{ x.licenceNo }}</span> }</td>
                      <td class="pj-num">{{ money(x.fee) }}</td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!a.loading() && !a.rows().length) {
              <pj-empty-state icon="ri-file-list-3-line" heading="No application matches" text="Try a shorter word." />
            }
            <pj-pagination [loading]="a.loading()" [total]="a.total()" [skip]="a.skip()" [limit]="a.limit()" one="application" many="applications"
              (skipChange)="a.setSkip($event)" (limitChange)="a.setLimit($event)" />
          </div>
        }
      </section>
    }

    <section class="trl-me-how" aria-labelledby="trl-how">
      <h2 id="trl-how">How it works</h2>
      <ol>
        <li><span><app-icon name="ri-edit-box-line" [size]="22"></app-icon></span><strong>Apply</strong><p>Pick your place and your trade. You see the fee as you type.</p></li>
        <li><span><app-icon name="ri-wallet-3-line" [size]="22"></app-icon></span><strong>Pay</strong><p>Pay online. Most shops get their licence the moment they pay.</p></li>
        <li><span><app-icon name="ri-shield-check-line" [size]="22"></app-icon></span><strong>Inspection</strong><p>Only risky trades are visited, within the days shown when you apply.</p></li>
        <li><span><app-icon name="ri-refresh-line" [size]="22"></app-icon></span><strong>Renew every year</strong><p>Renew by 31 March. After that a late fee is added.</p></li>
      </ol>
    </section>

    <app-trl-my-application [open]="!!openApp()" [applicationNo]="openApp()" (closed)="openApp.set('')" (changed)="refresh()"
      (licence)="openApp.set(''); certNo.set($event)" />
    <app-trl-pay-panel [open]="!!payNo()" [applicationNo]="payNo()" [amount]="payAmount()" (closed)="payNo.set(''); refresh()" (paid)="refresh()" />
    <app-trl-certificate-panel [open]="!!certNo()" [licenceNo]="certNo()" [path]="'/portal/licences/' + certNo() + '/certificate'" (closed)="certNo.set('')" />
    <app-trl-renew [open]="!!renewNo()" [licenceNo]="renewNo()" [name]="renewName()" (closed)="renewNo.set('')" (done)="refresh()" />
    <app-trl-change [open]="!!changeOf()" [licence]="changeOf()" (closed)="changeOf.set(null)" (done)="changeOf.set(null); refresh()" />
    <app-trl-petition [open]="!!petitionOf()" [licence]="petitionOf()" (closed)="petitionOf.set(null)" (filed)="refresh()" />
    <app-trl-gst [open]="!!gstOf()" [licence]="gstOf()" (closed)="gstOf.set(null)" (saved)="gstOf.set(null); done.set($event); licences.load()" />
    <app-trl-auto [open]="!!autoOf()" [licence]="autoOf()" (closed)="autoOf.set(null)" (saved)="autoOf.set(null); done.set($event); licences.load()" />
    <app-trl-claim [open]="claimOpen()" (closed)="claimOpen.set(false)" (saved)="claimOpen.set(false); done.set($event); refresh()" />
  `,
})
export class TrlMyComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly money = rupees;
  readonly date = dateText;

  readonly licences = new PjRegister<TrlMyLicence>((q) => this.trl.get<PjPage<TrlMyLicence>>('/portal/licences', q), {});
  /** Decided applications; the open ones are cards above. */
  readonly apps = new PjRegister<TrlApplicationRow>((q) => this.trl.get<PjPage<TrlApplicationRow>>('/portal/applications', q), { state: 'done' });
  /** Applications still open (with the desk, a fee to pay, sent back); a trader has a handful. */
  readonly open = signal<TrlApplicationRow[]>([]);
  readonly openApp = signal('');
  readonly payNo = signal('');
  readonly certNo = signal('');
  readonly claimOpen = signal(false);
  readonly renewNo = signal('');
  readonly renewName = signal('');
  readonly changeOf = signal<TrlMyLicence | null>(null);
  readonly petitionOf = signal<TrlMyLicence | null>(null);
  readonly gstOf = signal<TrlMyLicence | null>(null);
  readonly autoOf = signal<TrlMyLicence | null>(null);
  readonly done = signal('');

  readonly payAmount = computed(() => {
    const x = this.open().find((a) => a.applicationNo === this.payNo());
    return x?.toPay ?? x?.fee ?? 0;
  });

  /** The line in the hero: how many licences, and how many need the trader. */
  readonly counts = computed(() => {
    const rows = this.licences.rows();
    if (!this.licences.total() && !this.open().length) return null;
    return {
      total: this.licences.total(),
      inForce: rows.filter((x) => x.status === 'IN_FORCE').length,
      toRenew: rows.filter((x) => x.status === 'NOT_RENEWED' && x.renewal.canRenew).length,
      toPay: this.open().filter((x) => x.status === 'PAYMENT_DUE').length,
    };
  });

  /** Licences that need the trader first: to renew, suspended, waiting on a request, renewal open, then the rest. */
  readonly ordered = computed(() => {
    const rank = (x: TrlMyLicence) =>
      x.status === 'NOT_RENEWED' && x.renewal.canRenew ? 0 : x.status === 'SUSPENDED' ? 1 : x.payBy || x.openChange || (x.petition && x.petition.status !== 'DECIDED') ? 2
        : x.status === 'IN_FORCE' && x.renewal.canRenew ? 3 : x.status === 'IN_FORCE' ? 4 : 5;
    return [...this.licences.rows()].sort((a, b) => rank(a) - rank(b));
  });

  ngOnInit(): void {
    this.licences.limit.set(10);
    this.refresh();
  }

  refresh(): void {
    this.licences.load();
    this.apps.load();
    this.trl.get<PjPage<TrlApplicationRow>>('/portal/applications', { state: 'open', limit: 100 }).subscribe({
      next: (p) => this.open.set(p.items),
    });
  }

  openRenew(licenceNo: string): void {
    this.renewName.set(this.licences.rows().find((x) => x.licenceNo === licenceNo)?.name ?? '');
    this.renewNo.set(licenceNo);
  }

  licNext(x: TrlMyLicence): NextStep {
    const r = x.renewal;
    if (x.status === 'NOT_RENEWED') {
      if (!r.canRenew) return { tone: 'problem', icon: 'ri-error-warning-line', title: 'This licence has ended', text: r.reason ?? undefined };
      const total = r.total ?? 0;
      return { tone: 'problem', icon: 'ri-alarm-warning-line', title: `Renew for ${r.yearLabel}`,
               text: `It ended on ${dateText(x.validTo)}. ` + `${rupees(total)} to pay` + (r.latePercent ? `, with a late fee of ${r.latePercent}%.` : '.') };
    }
    if (x.status === 'SUSPENDED') return { tone: 'problem', icon: 'ri-forbid-line', title: 'This licence is suspended', text: 'Ask the licensing section what is needed to lift it.' };
    if (x.status === 'CLOSED' || x.status === 'CANCELLED') return { tone: 'neutral', icon: 'ri-archive-line', title: x.status === 'CLOSED' ? 'This licence is closed' : 'This licence was cancelled' };
    if (x.payBy) return { tone: 'pending', icon: 'ri-wallet-3-line', title: `Pay by ${dateText(x.payBy)}`, text: `The licence renewed by itself for ${r.yearLabel ?? x.yearLabel}. Pay by then and no late fee is added.` };
    if (x.openChange) return { tone: 'info', icon: 'ri-time-line', title: 'Your change is with the licensing section', text: `Application ${x.openChange}.` };
    if (x.petition) {
      return x.petition.status === 'DECIDED'
        ? { tone: 'done', icon: 'ri-scales-3-line', title: 'Your late-fee petition is decided', text: `${this.decisionText(x.petition.decision)} (${x.petition.caseNo}).` }
        : { tone: 'pending', icon: 'ri-scales-3-line', title: 'Your late-fee petition is with the Commissioner', text: `Case ${x.petition.caseNo}.` };
    }
    if (r.canRenew) return { tone: 'pending', icon: 'ri-calendar-event-line', title: `Renewal for ${r.yearLabel} is open`, text: `Renew before ${dateText(x.validTo)} and no late fee is added.` };
    return { tone: 'done', icon: 'ri-shield-check-line', title: `In force to ${dateText(x.validTo)}`, text: this.nextYear(r.reason) };
  }

  /** "In force to 31 Mar 2027. Renewals for next year open on 1 Jan 2027." without the part the title already says. */
  private nextYear(reason: string | null): string | undefined {
    return reason?.replace(/^In force to [^.]*\.\s*/, '') || undefined;
  }

  appTrack(x: TrlApplicationRow): TrackStep[] {
    const decided = x.status === 'PAYMENT_DUE';
    return [
      { label: 'Sent', icon: 'ri-send-plane-line', state: 'done' },
      { label: x.status === 'RETURNED' ? 'Sent back' : 'Decision', icon: 'ri-scales-3-line', state: decided ? 'done' : 'now' },
      { label: 'Licence', icon: 'ri-award-line', state: decided ? 'now' : 'todo' },
    ];
  }

  appNext(x: TrlApplicationRow): NextStep {
    if (x.status === 'PAYMENT_DUE') return { tone: 'info', icon: 'ri-wallet-3-line', title: `${rupees(x.toPay ?? x.fee)} to pay`, text: 'Approved. Pay and the licence is issued at once.' };
    if (x.status === 'RETURNED') return { tone: 'pending', icon: 'ri-reply-line', title: 'Sent back to you', text: 'Read the note from the licensing section and answer it.' };
    const c = x.clock;
    return { tone: c && c.daysLeft < 0 ? 'pending' : 'neutral', icon: 'ri-time-line', title: 'With the licensing section',
             text: c ? `A decision is due by ${dateText(c.dueOn)}, ${clockText(c).toLowerCase()}.` : undefined };
  }

  decisionText(d: string | null): string {
    return { KEEP: 'The late fee stays', REDUCE: 'The late fee is reduced and the difference refunded', WAIVE: 'The late fee is waived and refunded' }[d ?? ''] ?? 'See the order';
  }

  appStatus(x: TrlApplicationRow) {
    return appStatusOf(x.status);
  }

  tone(x: TrlMyLicence): PjTone {
    return statusOf({ status: x.status, validTo: x.validTo, owes: null, thisYear: null }).tone;
  }

  stateText(x: TrlMyLicence): string {
    return { IN_FORCE: 'In force', NOT_RENEWED: 'Ended', CLOSED: 'Closed', SUSPENDED: 'Suspended', CANCELLED: 'Cancelled' }[x.status] ?? x.status;
  }
}
