import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlApplicationRow, TrlMyLicence } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { OweComponent } from '../../../shared/citizen/citizen-ui.components';
import { dateText, moneyWhole } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent } from '../../../shared/ui';
import { TrlCertificatePanelComponent } from '../dialogs/certificate-panel/trl-certificate-panel.component';
import { TrlClaimComponent } from '../dialogs/claim/trl-claim.component';
import { TrlGstComponent } from '../dialogs/gst/trl-gst.component';
import { TrlMyApplicationComponent } from '../dialogs/my-application/trl-my-application.component';
import { TrlPayPanelComponent } from '../dialogs/pay-panel/trl-pay-panel.component';
import { TrlRenewComponent } from '../dialogs/renew/trl-renew.component';
import { TrlChangeComponent } from '../dialogs/change/trl-change.component';
import { TrlPetitionComponent } from '../dialogs/petition/trl-petition.component';
import { appStatusOf, statusOf } from '../trl-utils';

/**
 * My licences, the trader's home (TRL-T01, T19): what they owe at the top, their licences with the licence to print, and
 * their applications with where each stands.
 */
@Component({
  selector: 'app-trl-my',
  standalone: true,
  imports: [OweComponent, EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlCertificatePanelComponent, TrlClaimComponent, TrlMyApplicationComponent, TrlPayPanelComponent, TrlRenewComponent, TrlChangeComponent,
    TrlPetitionComponent, TrlGstComponent],
  template: `
    @if (band(); as b) {
      @if (b.kind === 'pay') {
        <pj-owe label="To pay" [amount]="b.amount" [line]="b.line" [payLabel]="'Pay ' + money(b.amount)" (pay)="payNo.set(b.no)" />
      } @else if (b.kind === 'renew') {
        <pj-owe label="To renew" [amount]="b.amount" [line]="b.line" [payLabel]="'Renew for ' + money(b.amount)" (pay)="openRenew(b.no)" />
      } @else if (b.kind === 'returned') {
        <div class="trl-notice" role="status"><p><b>{{ b.title }}</b> was sent back to you with a note.</p>
          <button type="button" class="pj-btn pj-btn-main" (click)="openApp.set(b.no)">Read the note and answer</button></div>
      } @else {
        <pj-owe [label]="b.title" [line]="b.line" />
      }
    }

    <section class="trl-portal-sect" aria-labelledby="trl-lic-h">
      <div class="trl-card-head">
        <h2 id="trl-lic-h" class="trl-portal-h2">Your licences</h2>
        <div class="trl-row-actions">
          <button type="button" class="pj-btn pj-btn-secondary" (click)="claimOpen.set(true)">Add a licence you hold</button>
          <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('apply')">Apply for a licence</button>
        </div>
      </div>
      @if (done()) { <p class="trl-done" role="status">{{ done() }}</p> }
      @let l = licences;
      @if (l.failed()) {
        <pj-error-state heading="We could not load your licences" (retry)="l.load()" />
      } @else {
        @if (l.total() > 3 || l.narrowed()) {
          <pj-filter-bar searchLabel="Search your licences" placeholder="Name or licence number" [(query)]="l.search" (search)="l.reload()" [showFilters]="false" />
        }
        <div class="trl-lic-grid" [attr.aria-busy]="l.loading()">
          @for (x of l.rows(); track x.id) {
            <article class="trl-lic-card">
              <h3>{{ x.name }}</h3>
              <p>{{ x.trade }}, {{ x.place }}</p>
              <p class="trl-lic-state"><pj-tag [tone]="tone(x)">{{ stateText(x) }}</pj-tag>
                <span>{{ x.status === 'IN_FORCE' ? 'to ' + date(x.validTo) : x.status === 'NOT_RENEWED' ? 'ended ' + date(x.validTo) : '' }}</span></p>
              <p class="trl-note">Licence <span class="pj-mono">{{ x.licenceNo }}</span>@if (x.paid) {, {{ money(x.paid) }} paid for {{ x.yearLabel }}}</p>
              @if (x.status !== 'CLOSED' && x.status !== 'CANCELLED') {
                <p class="trl-note">GST number
                  @if (x.gstin) { <span class="pj-mono">{{ x.gstin }}</span>, <button type="button" class="pj-link" (click)="gstOf.set(x)">change<span class="pj-sr-only"> the GST number of {{ x.name }}</span></button> }
                  @else { not given, <button type="button" class="pj-link" (click)="gstOf.set(x)">add it<span class="pj-sr-only"> for {{ x.name }}</span></button> }
                </p>
              }
              @if (x.petition; as p) {
                <p class="trl-note">Your petition <span class="pj-mono">{{ p.caseNo }}</span> against the late fee {{ p.status === 'DECIDED' ? 'is decided: ' + decisionText(p.decision) : 'is with the Commissioner' }}.</p>
              }
              @if (x.openChange) { <p class="trl-note">Your request to change this licence is with the licensing section.</p> }
              <div class="trl-lic-acts">
                @if (x.renewal.canRenew) {
                  <button type="button" class="pj-btn pj-btn-main" (click)="openRenew(x.licenceNo)">Renew for {{ money(x.renewal.total ?? 0) }}</button>
                }
                @if (x.status === 'IN_FORCE') {
                  <button type="button" class="pj-btn pj-btn-secondary" (click)="certNo.set(x.licenceNo)">View the licence</button>
                  @if (!x.openChange) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="changeOf.set(x)">Change, move or close</button> }
                }
                @if (x.lateFee > 0 && !x.petition) {
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="petitionOf.set(x)">Ask for the late fee back</button>
                }
              </div>
              @if (!x.renewal.canRenew && x.status === 'NOT_RENEWED' && x.renewal.reason) { <p class="trl-note">{{ x.renewal.reason }}</p> }
            </article>
          } @empty {
            @if (!l.loading()) {
              <pj-empty-state icon="ri-store-2-line" [heading]="l.narrowed() ? 'No licence matches' : 'No licences yet'"
                [text]="l.narrowed() ? 'Try a shorter word.' : 'Apply for one, or add a licence you already hold.'" />
            }
          }
        </div>
        @if (l.total() > l.limit()) {
          <pj-pagination [loading]="l.loading()" [total]="l.total()" [skip]="l.skip()" [limit]="l.limit()" one="licence" many="licences"
            (skipChange)="l.setSkip($event)" (limitChange)="l.setLimit($event)" />
        }
      }
    </section>

    <section class="trl-portal-sect" aria-labelledby="trl-apps-h">
      <h2 id="trl-apps-h" class="trl-portal-h2">Your applications</h2>
      @let a = apps;
      <pj-filter-bar searchLabel="Search your applications" placeholder="Name or application number" [(query)]="a.search" (search)="a.reload()" [showFilters]="false"
        [updatedAt]="a.loadedAt()" (refresh)="a.load()" />
      @if (a.failed()) {
        <pj-error-state heading="We could not load your applications" (retry)="a.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="a.loading()">
            <caption class="pj-sr-only">Your applications</caption>
            <thead><tr><th scope="col">Application</th><th scope="col" class="pj-col-md">Sent</th><th scope="col">Where it stands</th><th scope="col" class="pj-num">Fee</th></tr></thead>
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
            <pj-empty-state icon="ri-file-list-3-line" [heading]="a.narrowed() ? 'No application matches' : 'No applications yet'"
              [text]="a.narrowed() ? 'Try a shorter word.' : 'Applications you send show here, with where each stands.'" />
          }
          <pj-pagination [loading]="a.loading()" [total]="a.total()" [skip]="a.skip()" [limit]="a.limit()" one="application" many="applications"
            (skipChange)="a.setSkip($event)" (limitChange)="a.setLimit($event)" />
        </div>
      }
    </section>

    <app-trl-my-application [open]="!!openApp()" [applicationNo]="openApp()" (closed)="openApp.set('')" (changed)="refresh()"
      (licence)="openApp.set(''); certNo.set($event)" />
    <app-trl-pay-panel [open]="!!payNo()" [applicationNo]="payNo()" [amount]="band()?.amount ?? 0" (closed)="payNo.set(''); refresh()" (paid)="refresh()" />
    <app-trl-certificate-panel [open]="!!certNo()" [licenceNo]="certNo()" [path]="'/portal/licences/' + certNo() + '/certificate'" (closed)="certNo.set('')" />
    <app-trl-renew [open]="!!renewNo()" [licenceNo]="renewNo()" [name]="renewName()" (closed)="renewNo.set('')" (done)="refresh()" />
    <app-trl-change [open]="!!changeOf()" [licence]="changeOf()" (closed)="changeOf.set(null)" (done)="changeOf.set(null); refresh()" />
    <app-trl-petition [open]="!!petitionOf()" [licence]="petitionOf()" (closed)="petitionOf.set(null)" (filed)="refresh()" />
    <app-trl-gst [open]="!!gstOf()" [licence]="gstOf()" (closed)="gstOf.set(null)" (saved)="gstOf.set(null); done.set($event); licences.load()" />
    <app-trl-claim [open]="claimOpen()" (closed)="claimOpen.set(false)" (saved)="claimOpen.set(false); done.set($event); licences.load()" />
  `,
})
export class TrlMyComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly money = moneyWhole;
  readonly date = dateText;

  readonly licences = new PjRegister<TrlMyLicence>((q) => this.trl.get<PjPage<TrlMyLicence>>('/portal/licences', q), {});
  readonly apps = new PjRegister<TrlApplicationRow>((q) => this.trl.get<PjPage<TrlApplicationRow>>('/portal/applications', q), {});
  /** Every open application, for the band at the top (a trader has a handful). */
  private readonly pending = signal<TrlApplicationRow[]>([]);
  readonly openApp = signal('');
  readonly payNo = signal('');
  readonly certNo = signal('');
  readonly claimOpen = signal(false);
  readonly renewNo = signal('');
  readonly renewName = signal('');
  readonly changeOf = signal<TrlMyLicence | null>(null);
  readonly petitionOf = signal<TrlMyLicence | null>(null);
  readonly gstOf = signal<TrlMyLicence | null>(null);
  readonly done = signal('');

  /** The one thing at the top: a fee to pay, an application sent back, or that all is well. */
  readonly band = computed(() => {
    const due = this.pending().filter((x) => x.status === 'PAYMENT_DUE');
    if (due.length) {
      const first = due[0];
      return { kind: 'pay', no: first.applicationNo, title: first.title, amount: first.fee,
               line: due.length === 1 ? `${first.title} is approved. Pay and the licence is issued at once.`
                                      : `${due.length} applications are approved. This is the fee for ${first.title}.` };
    }
    const ended = this.licences.rows().find((x) => x.status === 'NOT_RENEWED' && x.renewal.canRenew);
    if (ended) {
      const r = ended.renewal;
      return { kind: 'renew', no: ended.licenceNo, title: ended.name, amount: r.total ?? 0,
               line: `${ended.name}: the licence ended on ${dateText(ended.validTo)}. Renew for ${r.yearLabel}` + (r.latePercent ? `, with the ${r.latePercent}% late fee.` : '.') };
    }
    const back = this.pending().find((x) => x.status === 'RETURNED');
    if (back) return { kind: 'returned', no: back.applicationNo, title: back.title, amount: 0, line: '' };
    const inForce = this.licences.rows().filter((x) => x.status === 'IN_FORCE');
    if (!inForce.length) return null;
    return { kind: 'clear', no: '', title: inForce.length === 1 ? 'Your licence is in force' : 'Your licences are in force', amount: 0,
             line: inForce[0].renewal.canRenew ? `To ${dateText(inForce[0].validTo)}. Renewal for ${inForce[0].renewal.yearLabel} is open now.`
                                               : inForce[0].renewal.reason || `To ${dateText(inForce[0].validTo)}.` };
  });

  ngOnInit(): void {
    this.licences.limit.set(10);
    this.refresh();
  }

  refresh(): void {
    this.licences.load();
    this.apps.load();
    this.trl.get<PjPage<TrlApplicationRow>>('/portal/applications', { limit: 100 }).subscribe({
      next: (p) => this.pending.set(p.items.filter((x) => x.status === 'PAYMENT_DUE' || x.status === 'RETURNED')),
    });
  }

  openRenew(licenceNo: string): void {
    this.renewName.set(this.licences.rows().find((x) => x.licenceNo === licenceNo)?.name ?? '');
    this.renewNo.set(licenceNo);
  }

  decisionText(d: string | null): string {
    return { KEEP: 'the late fee stays', REDUCE: 'the late fee is reduced and the difference refunded', WAIVE: 'the late fee is waived and refunded' }[d ?? ''] ?? 'see the order';
  }

  appStatus(x: TrlApplicationRow) {
    return appStatusOf(x.status);
  }

  tone(x: TrlMyLicence) {
    return statusOf({ status: x.status, validTo: x.validTo, owes: null, thisYear: null }).tone;
  }

  stateText(x: TrlMyLicence): string {
    return { IN_FORCE: 'In force', NOT_RENEWED: 'Ended', CLOSED: 'Closed', SUSPENDED: 'Suspended', CANCELLED: 'Cancelled' }[x.status] ?? x.status;
  }
}
