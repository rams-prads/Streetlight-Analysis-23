import { Component, OnInit, inject, output, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { BpmService } from '../../../core/services/bpm.service';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { stepButtons } from '../bpm-steps';
import { BpmCompletionComponent } from '../dialogs/bpm-completion.component';
import { BpmCaseComponent } from '../parts/bpm-case.component';
import { BpmApplication, BpmSetup, actionText, bpmNext, bpmTrack, dateTimeText, errorText, routeText, rupees, statusText, statusTone } from '../bpm-utils';

/**
 * The owner's own building permissions page: one card per application with where it stands, what happens next and the one thing
 * to do (pay the fee or a penalty, tell the town planning section work has started, view the permit). New owners see how it works.
 */
@Component({
  selector: 'app-bpm-mine',
  standalone: true,
  imports: [...PJ_UI, IconComponent, AskDialogComponent, BpmCompletionComponent, BpmCaseComponent],
  template: `
    <section class="fnc-me-hero" aria-labelledby="bpm-me-title">
      <div>
        <span class="fnc-hero-kicker"><app-icon name="ri-home-gear-line" [size]="18"></app-icon> Building permission, TS-bPASS</span>
        <h1 id="bpm-me-title">Your buildings</h1>
        <p>Apply for permission to build, pay, and follow your permit to the occupancy certificate.</p>
      </div>
      <button type="button" class="pj-btn fnc-btn-light fnc-big" (click)="navigate.emit('apply')"><app-icon name="ri-add-line" [size]="20"></app-icon> Apply to build</button>
    </section>

    @if (notice(); as n) { <div class="ptx-alert" [class.error]="n.tone === 'error'" [class.ok]="n.tone === 'ok'" role="status">{{ n.text }}</div> }

    @if (failed()) {
      <pj-error-state heading="We could not load your applications" (retry)="load()" />
    } @else if (items() === null) {
      <div class="fnc-me-grid"><div class="fnc-me-card fnc-me-ghost"></div><div class="fnc-me-card fnc-me-ghost"></div></div>
    } @else if (!items()!.length) {
      <section class="fnc-me-empty">
        <span class="fnc-me-empty-icon"><app-icon name="ri-home-5-line" [size]="32"></app-icon></span>
        <h2>No applications yet</h2>
        <p>You need permission before building, adding a floor or changing a building's use. Small houses only need to be registered.</p>
        <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="navigate.emit('apply')">Start an application</button>
      </section>
    } @else {
      <div class="fnc-me-grid">
        @for (a of items()!; track a.appNo) {
          <article class="fnc-me-card" [attr.aria-labelledby]="'me-' + a.appNo">
            <header class="fnc-me-head">
              <div>
                <h2 [id]="'me-' + a.appNo">{{ a.projectName }}</h2>
                <span class="fnc-me-sub">{{ routeText(a.route) }} · {{ a.useEn }} · {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }}</span>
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
              @if (a.can?.pay) {
                <button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="busy() === a.appNo" (click)="pay(a)">
                  <app-icon name="ri-secure-payment-line" [size]="20"></app-icon> {{ busy() === a.appNo ? 'Paying…' : 'Pay ' + rupees(a.status === 'FEE_DUE' ? a.fee : a.penaltyDue) }}</button>
              }
              @if (a.can?.commence) {
                <button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="busy() === a.appNo" (click)="commence(a)">
                  <app-icon name="ri-hammer-line" [size]="20"></app-icon> Tell us work has started</button>
              }
              @for (b of steps(a); track b.text) {
                <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="b.main" [class.pj-btn-secondary]="!b.main" [disabled]="busy() === a.appNo" (click)="about.set(a); b.complete ? finishing.set(a) : asking.set(b.ask!())">
                  <app-icon [name]="b.icon" [size]="20"></app-icon> {{ b.text }}</button>
              }
              @if (a.permitNo && a.status !== 'REVOKED') {
                <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!busyNext(a)" [class.pj-btn-secondary]="busyNext(a)"
                  (click)="navigate.emit('permit/' + a.appNo)"><app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> {{ hasCertificate(a) ? 'View certificates' : 'View permit' }}</button>
              }
              <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-expanded]="full()?.appNo === a.appNo" (click)="details(a)">{{ full()?.appNo === a.appNo ? 'Hide details' : 'See details' }}<span class="pj-sr-only"> of {{ a.projectName }}</span></button>
              <span class="fnc-me-ref pj-mono">{{ a.appNo }}</span>
            </div>
            @if (a.can?.pay) { <p class="fnc-me-note">Test system: payments go through a stand-in gateway and no money moves.</p> }
            @if (a.objections && a.status !== 'REVOKED') { <p class="fnc-me-note">{{ a.objectionsOpen ? 'Someone has objected to this permit. The town planning section will visit the site.' : 'An objection to this permit was checked and answered.' }}</p> }
            @if (full()?.appNo === a.appNo) {
              <div class="bpm-me-more">
                <app-bpm-case [a]="full()!" />
                <section class="fnc-block"><h3 class="fnc-block-title">What happened</h3>
                  <ol class="fnc-timeline">@for (e of full()!.events.slice().reverse(); track $index) { <li [class]="'ev-' + e.action"><strong>{{ actionText(e.action) }}</strong><span>{{ e.remark }}</span><span class="fnc-ev-when">{{ dateTimeText(e.at) }}</span></li> }</ol></section>
              </div>
            }
          </article>
        }
      </div>
    }

    <section class="fnc-me-how" aria-labelledby="bpm-how">
      <h2 id="bpm-how">How it works</h2>
      <ol>
        <li><span><app-icon name="ri-edit-box-line" [size]="22"></app-icon></span><strong>Apply</strong><p>Describe the plot and the building. The plan is checked against the rules as you type.</p></li>
        <li><span><app-icon name="ri-wallet-3-line" [size]="22"></app-icon></span><strong>Pay</strong><p>Small houses get their permit as soon as the fee is paid. Bigger buildings are decided within 21 days.</p></li>
        <li><span><app-icon name="ri-hammer-line" [size]="22"></app-icon></span><strong>Build</strong><p>Mortgage a tenth of the building to the city if asked, then tell us when work starts. We check it at plinth and roof level.</p></li>
        <li><span><app-icon name="ri-home-smile-line" [size]="22"></app-icon></span><strong>Move in</strong><p>Tell us when the building, or a part of it, is finished. The occupancy certificate follows within 15 days.</p></li>
      </ol>
    </section>
    @if (asking(); as q) { <pj-ask [ask]="q" [api]="bpm.at(about()?.appNo || '')" (closed)="answered($event)" /> }
    @if (finishing(); as f) { <app-bpm-completion [a]="f" (closed)="answered($event)" /> }
  `,
})
export class BpmMineComponent implements OnInit {
  readonly navigate = output<string>();
  readonly bpm = inject(BpmService);
  readonly setup = signal<BpmSetup | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly finishing = signal<BpmApplication | null>(null);
  /** The application a form is about. */
  readonly about = signal<BpmApplication | null>(null);
  /** The one shown in full, with its receipts. */
  readonly full = signal<BpmApplication | null>(null);
  readonly actionText = actionText;
  readonly dateTimeText = dateTimeText;
  readonly items = signal<BpmApplication[] | null>(null);
  readonly failed = signal(false);
  readonly busy = signal('');
  readonly notice = signal<{ tone: 'ok' | 'error'; text: string } | null>(null);
  readonly routeText = routeText;
  readonly statusText = statusText;
  readonly statusTone = statusTone;
  readonly rupees = rupees;
  readonly track = bpmTrack;

  ngOnInit(): void {
    this.load();
    this.bpm.get<BpmSetup>('/setup').subscribe({ next: (s) => this.setup.set(s), error: () => undefined });
  }

  next(a: BpmApplication) {
    return bpmNext(a, true);
  }

  steps(a: BpmApplication) {
    const s = this.setup();
    return s ? stepButtons(a, s) : [];
  }

  busyNext(a: BpmApplication): boolean {
    return !!(a.can?.pay || a.can?.commence || this.steps(a).some((b) => b.main));
  }

  hasCertificate(a: BpmApplication): boolean {
    return !!a.ocNo || a.completions.some((c) => c.state === 'ISSUED');
  }

  details(a: BpmApplication): void {
    if (this.full()?.appNo === a.appNo) this.full.set(null);
    else this.fetch(a.appNo);
  }

  private fetch(no: string): void {
    this.bpm.get<BpmApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({ next: (x) => this.full.set(x), error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }) });
  }

  answered(done: { text: string; answer: BpmApplication } | null): void {
    this.asking.set(null);
    this.finishing.set(null);
    if (done) this.show(done.answer, done.text);
  }

  private show(x: BpmApplication, text: string): void {
    this.notice.set({ tone: 'ok', text });
    this.items.update((list) => (list || []).map((i) => (i.appNo === x.appNo ? x : i)));
    if (this.full()?.appNo === x.appNo) this.fetch(x.appNo);
  }

  load(): void {
    this.failed.set(false);
    this.bpm.get<Page<BpmApplication>>('/applications', { limit: 50 }).subscribe({
      next: (p) => this.items.set(p.items),
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  pay(a: BpmApplication): void {
    const penalty = a.status !== 'FEE_DUE' && a.penaltyDue;
    this.run(a, this.bpm.post<BpmApplication & { receiptNo?: string }>(`/applications/${a.appNo}/pay`), (x: BpmApplication & { receiptNo?: string }) => penalty
      ? `${rupees(penalty)} paid. Receipt ${x.receiptNo}.`
      : x.permitNo ? `Paid ${rupees(x.fee)}. Your permit ${x.permitNo} is ready.` : `Paid ${rupees(x.fee)}. Receipt ${x.receiptNo || x.feeRef}. The town planning section checks your plan next.`);
  }

  commence(a: BpmApplication): void {
    this.run(a, this.bpm.post<BpmApplication>(`/applications/${a.appNo}/actions`, { action: 'COMMENCE' }),
      () => 'Thank you. The town planning section will inspect the building at plinth level.');
  }

  private run(a: BpmApplication, call: Observable<BpmApplication>, text: (x: BpmApplication) => string): void {
    this.busy.set(a.appNo);
    this.notice.set(null);
    call.subscribe({
      next: (x) => {
        this.busy.set('');
        this.show(x, text(x));
      },
      error: (e) => {
        this.busy.set('');
        this.notice.set({ tone: 'error', text: errorText(e) });
      },
    });
  }
}
