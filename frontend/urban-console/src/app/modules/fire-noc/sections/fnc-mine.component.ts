import { Component, OnInit, inject, output, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { FncService } from '../../../core/services/fnc.service';
import { FeeLinesComponent } from '../../../shared/fee-desk';
import { PJ_UI } from '../../../shared/ui';
import { FncPlanComponent } from '../dialogs/fnc-plan.component';
import { FncPlanChecksComponent } from '../parts/fnc-plan-checks.component';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncApplication, actionText, dateTimeText, errorText, fncNext, fncTrack, kindText, rupees, statusText, statusTone } from '../fnc-utils';

/**
 * The applicant's own Fire NOC page: one card per application with where it stands, what happens next and the one thing to do
 * (pay, view the certificate, renew). New applicants see how it works and a button to apply.
 */
@Component({
  selector: 'app-fnc-mine',
  standalone: true,
  imports: [...PJ_UI, IconComponent, FeeLinesComponent, FncPlanComponent, FncPlanChecksComponent],
  template: `
    <section class="fnc-me-hero" aria-labelledby="fnc-me-title">
      <div>
        <span class="fnc-hero-kicker"><app-icon name="ri-fire-line" [size]="18"></app-icon> Fire safety clearance</span>
        <h1 id="fnc-me-title">Your Fire NOCs</h1>
        <p>Apply, pay and follow your fire safety certificate in one place.</p>
      </div>
      <button type="button" class="pj-btn fnc-btn-light fnc-big" (click)="navigate.emit('apply')"><app-icon name="ri-add-line" [size]="20"></app-icon> Apply for a Fire NOC</button>
    </section>

    @if (notice(); as n) { <div class="ptx-alert" [class.error]="n.tone === 'error'" [class.ok]="n.tone === 'ok'" role="status">{{ n.text }}</div> }

    @if (failed()) {
      <pj-error-state heading="We could not load your applications" (retry)="load()" />
    } @else if (items() === null) {
      <div class="fnc-me-grid"><div class="fnc-me-card fnc-me-ghost"></div><div class="fnc-me-card fnc-me-ghost"></div></div>
    } @else if (!items()!.length) {
      <section class="fnc-me-empty">
        <span class="fnc-me-empty-icon"><app-icon name="ri-building-2-line" [size]="32"></app-icon></span>
        <h2>No applications yet</h2>
        <p>A Fire NOC confirms your building meets fire safety rules. Most buildings where people gather need one.</p>
        <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="navigate.emit('apply')">Start an application</button>
      </section>
    } @else {
      <div class="fnc-me-grid">
        @for (a of items()!; track a.appNo) {
          <article class="fnc-me-card" [attr.aria-labelledby]="'me-' + a.appNo">
            <header class="fnc-me-head">
              <div>
                <h2 [id]="'me-' + a.appNo">{{ a.buildingName }}</h2>
                <span class="fnc-me-sub">{{ kindText(a.kind) }}, {{ a.occupancyEn.toLowerCase() }}{{ a.permitAppNo ? ', for permit ' + a.permitAppNo : '' }}</span>
              </div>
              <pj-tag [tone]="statusTone(a)">{{ statusText(a.status) }}</pj-tag>
            </header>

            <ol class="fnc-track" aria-label="Progress">
              @for (s of track(a); track s.label) {
                <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stop]="s.state === 'stop'">
                  <span class="fnc-track-dot" aria-hidden="true"><app-icon [name]="s.state === 'done' ? 'ri-check-line' : s.state === 'stop' ? 'ri-close-line' : s.icon" [size]="16"></app-icon></span>
                  <span class="fnc-track-label">{{ s.label }}</span>
                </li>
              }
            </ol>

            @if (next(a); as n) {
              <div [class]="'fnc-me-next tone-' + n.tone">
                <app-icon [name]="n.icon" [size]="22"></app-icon>
                <div><strong>{{ n.title }}</strong>@if (n.text) { <span>{{ n.text }}</span> }</div>
              </div>
            }

            <div class="fnc-me-actions">
              @if (a.can?.plan) {
                <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!a.planOk" [class.pj-btn-secondary]="a.planOk" (click)="planning.set(a)"><app-icon name="ri-draft-line" [size]="20"></app-icon> {{ a.planAt ? 'Change the fire plan' : 'Give the fire plan' }}</button>
              }
              @if (a.status === 'FEE_DUE') {
                <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!a.can?.plan || a.planOk" [class.pj-btn-secondary]="a.can?.plan && !a.planOk" [disabled]="paying() === a.appNo" (click)="pay(a)">
                  <app-icon name="ri-secure-payment-line" [size]="20"></app-icon> {{ paying() === a.appNo ? 'Paying…' : 'Pay ' + rupees(a.fee) }}</button>
              }
              @if (a.status === 'ISSUED') {
                <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="navigate.emit('certificate/' + a.appNo)">
                  <app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> View certificate</button>
                @if (a.expiresInDays != null && a.expiresInDays <= 60) {
                  <button type="button" class="pj-btn pj-btn-secondary fnc-big" (click)="navigate.emit('apply')"><app-icon name="ri-refresh-line" [size]="20"></app-icon> Renew</button>
                }
              }
              <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-expanded]="full()?.appNo === a.appNo" (click)="details(a)">{{ full()?.appNo === a.appNo ? 'Hide details' : 'See details' }}<span class="pj-sr-only"> of {{ a.buildingName }}</span></button>
              <span class="fnc-me-ref pj-mono">{{ a.appNo }}</span>
            </div>
            @if (a.status === 'FEE_DUE') { <p class="fnc-me-note">Test system: payments go through a stand-in gateway and no money moves.</p> }
            @if (full(); as f) { @if (f.appNo === a.appNo) {
              <div class="fnc-me-more">
                @if (f.planAt) { <section class="fnc-block"><h3 class="fnc-block-title">Fire plan</h3><app-fnc-plan-checks [checks]="f.planChecks || []" /></section> }
                @if (f.money && (f.money.receipts.length || f.money.refunds.length)) { <section class="fnc-block"><h3 class="fnc-block-title">Receipts and refunds</h3><pj-fee-lines [money]="f.money" [api]="fnc" module="Fire NOC" /></section> }
                <section class="fnc-block"><h3 class="fnc-block-title">What happened</h3><ol class="fnc-timeline">@for (e of f.events.slice().reverse(); track $index) { <li [class]="'ev-' + e.action"><strong>{{ actionText(e.action) }}</strong><span>{{ e.remark }}</span><span class="fnc-ev-when">{{ dateTimeText(e.at) }}</span></li> }</ol></section>
              </div>
            } }
          </article>
        }
      </div>
    }

    <section class="fnc-me-how" aria-labelledby="fnc-how">
      <h2 id="fnc-how">How it works</h2>
      <ol>
        <li><span><app-icon name="ri-edit-box-line" [size]="22"></app-icon></span><strong>Apply</strong><p>Tell us about the building. You see the risk grade and fee as you type.</p></li>
        <li><span><app-icon name="ri-wallet-3-line" [size]="22"></app-icon></span><strong>Pay</strong><p>Pay the fee online. The fire cell starts checking straight away.</p></li>
        <li><span><app-icon name="ri-shield-check-line" [size]="22"></app-icon></span><strong>Check</strong><p>A new building’s fire plan is checked against the building code. A finished building is visited.</p></li>
        <li><span><app-icon name="ri-award-line" [size]="22"></app-icon></span><strong>Certificate</strong><p>Download your NOC with a QR code anyone can scan to check it.</p></li>
      </ol>
    </section>
    @if (planning(); as f) { <app-fnc-plan [a]="f" (closed)="planned($event)" /> }
  `,
})
export class FncMineComponent implements OnInit {
  readonly navigate = output<string>();
  readonly fnc = inject(FncService);
  readonly planning = signal<FncApplication | null>(null);
  readonly full = signal<FncApplication | null>(null);
  readonly actionText = actionText;
  readonly dateTimeText = dateTimeText;
  readonly items = signal<FncApplication[] | null>(null);
  readonly failed = signal(false);
  readonly paying = signal('');
  readonly notice = signal<{ tone: 'ok' | 'error'; text: string } | null>(null);
  readonly kindText = kindText;
  readonly statusText = statusText;
  readonly statusTone = statusTone;
  readonly rupees = rupees;
  readonly track = fncTrack;

  ngOnInit(): void {
    this.load();
  }

  next(a: FncApplication) {
    return fncNext(a, true);
  }

  details(a: FncApplication): void {
    if (this.full()?.appNo === a.appNo) this.full.set(null);
    else this.fetch(a.appNo);
  }

  private fetch(no: string): void {
    this.fnc.get<FncApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({ next: (x) => this.full.set(x), error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }) });
  }

  planned(done: { text: string; answer: FncApplication } | null): void {
    this.planning.set(null);
    if (done) this.show(done.answer, done.answer.planOk ? 'ok' : 'error', done.text);
  }

  private show(x: FncApplication, tone: 'ok' | 'error', text: string): void {
    this.notice.set({ tone, text });
    this.items.update((list) => (list || []).map((i) => (i.appNo === x.appNo ? x : i)));
    if (this.full()?.appNo === x.appNo) this.fetch(x.appNo);
  }

  load(): void {
    this.failed.set(false);
    this.fnc.get<Page<FncApplication>>('/applications', { limit: 50 }).subscribe({
      next: (p) => this.items.set(p.items),
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  pay(a: FncApplication): void {
    this.paying.set(a.appNo);
    this.notice.set(null);
    this.fnc.post<FncApplication>(`/applications/${a.appNo}/pay`).subscribe({
      next: (x) => {
        this.paying.set('');
        this.show(x, 'ok', `Paid ${rupees(x.fee)} for ${x.buildingName}. ${x.planNeeded && !x.planOk ? 'Give the fire plan next.' : 'The fire cell decides next.'}`);
      },
      error: (e) => {
        this.paying.set('');
        this.notice.set({ tone: 'error', text: errorText(e) });
      },
    });
  }
}
