import { Component, OnInit, inject, output, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmApplication, bpmNext, bpmTrack, errorText, routeText, rupees, statusText, statusTone } from '../bpm-utils';

/**
 * The owner's own building permissions page: one card per application with where it stands, what happens next and the one thing
 * to do (pay the fee or a penalty, tell the town planning section work has started, view the permit). New owners see how it works.
 */
@Component({
  selector: 'app-bpm-mine',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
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
                <span class="fnc-me-sub">{{ routeText(a.route) }} · {{ a.useEn }} · {{ a.floors }} floors</span>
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
                  <app-icon name="ri-secure-payment-line" [size]="20"></app-icon> {{ busy() === a.appNo ? 'Paying…' : 'Pay ' + rupees(a.status === 'FEE_DUE' ? a.fee : a.penalty) }}</button>
              }
              @if (a.can?.commence) {
                <button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="busy() === a.appNo" (click)="commence(a)">
                  <app-icon name="ri-hammer-line" [size]="20"></app-icon> Tell us work has started</button>
              }
              @if (a.permitNo && a.status !== 'REVOKED') {
                <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!a.can?.pay && !a.can?.commence" [class.pj-btn-secondary]="a.can?.pay || a.can?.commence"
                  (click)="navigate.emit('permit/' + a.appNo)"><app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> {{ a.ocNo ? 'View certificates' : 'View permit' }}</button>
              }
              <span class="fnc-me-ref pj-mono">{{ a.appNo }}</span>
            </div>
            @if (a.can?.pay) { <p class="fnc-me-note">Test system: payments go through a stand-in gateway and no money moves.</p> }
          </article>
        }
      </div>
    }

    <section class="fnc-me-how" aria-labelledby="bpm-how">
      <h2 id="bpm-how">How it works</h2>
      <ol>
        <li><span><app-icon name="ri-edit-box-line" [size]="22"></app-icon></span><strong>Apply</strong><p>Describe the plot and the building. The plan is checked against the rules as you type.</p></li>
        <li><span><app-icon name="ri-wallet-3-line" [size]="22"></app-icon></span><strong>Pay</strong><p>Small houses get their permit as soon as the fee is paid. Bigger buildings are decided within 21 days.</p></li>
        <li><span><app-icon name="ri-hammer-line" [size]="22"></app-icon></span><strong>Build</strong><p>Tell us when work starts. The building is checked at plinth and roof level.</p></li>
        <li><span><app-icon name="ri-home-smile-line" [size]="22"></app-icon></span><strong>Move in</strong><p>Get the occupancy certificate, with a QR code anyone can scan to check it.</p></li>
      </ol>
    </section>
  `,
})
export class BpmMineComponent implements OnInit {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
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
  }

  next(a: BpmApplication) {
    return bpmNext(a, true);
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
    const penalty = a.status !== 'FEE_DUE';
    this.run(a, this.bpm.post<BpmApplication>(`/applications/${a.appNo}/pay`), (x) => penalty
      ? `Penalty of ${rupees(x.penalty)} paid. Receipt ${x.feeRef}.`
      : x.permitNo ? `Paid ${rupees(x.fee)}. Your permit ${x.permitNo} is ready.` : `Paid ${rupees(x.fee)}. Receipt ${x.feeRef}. The town planning section checks your plan next.`);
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
        this.notice.set({ tone: 'ok', text: text(x) });
        this.items.update((list) => (list || []).map((i) => (i.appNo === x.appNo ? x : i)));
      },
      error: (e) => {
        this.busy.set('');
        this.notice.set({ tone: 'error', text: errorText(e) });
      },
    });
  }
}
