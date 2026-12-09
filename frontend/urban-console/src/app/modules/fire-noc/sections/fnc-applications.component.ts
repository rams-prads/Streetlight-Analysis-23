import { Component, Input, OnInit, inject, output, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { FncService } from '../../../core/services/fnc.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import {
  FncApplication, GRADES, GRADE_VAR, actionText, dateTimeText, dayText, errorText, gradeText, gradeTone, kindText, rupees, statusText, statusTone,
} from '../fnc-utils';

const VIEWS: { [v: string]: { [k: string]: string } } = {
  '': {}, inspection: { status: 'INSPECTION' }, expiring: { view: 'expiring' }, issued: { status: 'ISSUED' }, fee_due: { status: 'FEE_DUE' },
};

/**
 * Every Fire NOC application (FNC-N03..N10): search, filter by stage and risk, and open one in the record panel to pay, book the
 * joint inspection, tick the safety checklist, issue the certificate or reject. Citizens see their own applications here.
 */
@Component({
  selector: 'app-fnc-applications',
  standalone: true,
  imports: [FormsModule, DecimalPipe, ...PJ_UI, PtxOutcomeComponent, IconComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Fire NOC applications">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search applications" placeholder="Application or NOC number, building, address or applicant" [(query)]="r.search"
          (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)"
          [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Stage">
            <select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['status']">Any stage</option>
              @for (s of stages; track s) { <option [value]="s" [selected]="r.filters()['status'] === s">{{ statusText(s) }}</option> }
            </select>
          </pj-field>
          <pj-field label="Risk">
            <select class="pj-input" (change)="r.setFilter('grade', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['grade']">Any risk</option>
              @for (g of grades; track g) { <option [value]="g" [selected]="r.filters()['grade'] === g">{{ gradeText(g) }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state heading="We could not load the applications" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Fire NOC applications, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Building and application</th><th scope="col" class="pj-col-md">Kind</th><th scope="col">Risk</th>
              <th scope="col" class="pj-col-md">Fee</th><th scope="col">Stage</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [1, 3], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (a of r.rows(); track a.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === a.id">
                    <td><button type="button" class="pj-row-link" (click)="openRow(a)">{{ a.buildingName }}</button>
                      <span class="pj-cell-sub pj-mono">{{ a.appNo }}</span></td>
                    <td class="pj-col-md">{{ kindText(a.kind) }}<span class="ptx-cell-note">{{ a.occupancyEn }}</span></td>
                    <td><span class="fnc-grade"><i [style.background]="'var(' + gradeVar(a.riskGrade) + ')'"></i>{{ gradeText(a.riskGrade) }}</span>
                      </td>
                    <td class="pj-col-md pj-num">{{ rupees(a.fee) }}</td>
                    <td><pj-tag [tone]="statusTone(a)">{{ statusText(a.status) }}</pj-tag>
                      @if (a.status === 'ISSUED' && a.validUntil) { <span class="ptx-cell-note">until {{ dayText(a.validUntil) }}</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-fire-line" heading="No applications match" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="application" many="applications"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="open()?.buildingName || ''" (closed)="r.closePanel()">
      @if (open(); as a) { <pj-tag pjPanelTag [tone]="statusTone(a)">{{ statusText(a.status) }}</pj-tag> }
      @if (open(); as a) {
        <p class="fnc-p-ref"><span class="pj-mono">{{ a.appNo }}</span> · {{ kindText(a.kind) }} · received {{ dayText(a.createdAt) }}</p>

        <ol class="fnc-track" aria-label="Progress">
          @for (s of track(a); track s.label) {
            <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stop]="s.state === 'stop'">
              <span class="fnc-track-dot" aria-hidden="true"><app-icon [name]="s.state === 'done' ? 'ri-check-line' : s.state === 'stop' ? 'ri-close-line' : s.icon" [size]="16"></app-icon></span>
              <span class="fnc-track-label">{{ s.label }}</span>
            </li>
          }
        </ol>

        <section class="fnc-next" [class]="'fnc-next tone-' + next(a).tone" aria-labelledby="fnc-next-title">
          <div class="fnc-next-head">
            <span class="fnc-next-icon"><app-icon [name]="next(a).icon" [size]="26"></app-icon></span>
            <div>
              <span class="fnc-next-kicker">Next step</span>
              <h3 id="fnc-next-title">{{ next(a).title }}</h3>
              <p>{{ next(a).text }}</p>
            </div>
          </div>
          @if (a.can; as can) {
            @switch (mode()) {
              @case ('schedule') {
                <pj-field label="Date and time of the joint inspection"><input class="pj-input" type="datetime-local" [(ngModel)]="when" /></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="!when" (click)="act('SCHEDULE')">Book the inspection</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @case ('inspect') {
                <p class="fnc-next-note">Tick each measure the inspector found in place, in the checklist below.</p>
                <pj-field label="What the inspector saw (optional)"><textarea class="pj-input" rows="2" [(ngModel)]="remark"></textarea></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('INSPECT')">Save the inspection</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @case ('reject') {
                <pj-field label="Why it is rejected (the applicant reads this)"><textarea class="pj-input" rows="2" [(ngModel)]="remark"></textarea></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-danger-fill fnc-big" [disabled]="!remark.trim()" (click)="act('REJECT')">Reject the application</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @default {
                @if (can.pay || can.issue || can.schedule || can.inspect || can.reject || a.status === 'ISSUED') {
                  <div class="pj-btn-row">
                    @if (can.pay) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="pay()"><app-icon name="ri-secure-payment-line" [size]="20"></app-icon> Pay {{ rupees(a.fee) }}</button> }
                    @if (can.issue) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('ISSUE')"><app-icon name="ri-award-line" [size]="20"></app-icon> Issue the Fire NOC</button> }
                    @if (can.schedule) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="mode.set('schedule')"><app-icon name="ri-calendar-event-line" [size]="20"></app-icon> Book the inspection</button> }
                    @if (can.inspect) { <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!a.inspectedAt" [class.pj-btn-secondary]="!!a.inspectedAt" (click)="startInspect(a)"><app-icon name="ri-clipboard-line" [size]="20"></app-icon> {{ a.inspectedAt ? 'Inspect again' : 'Record the inspection' }}</button> }
                    @if (a.status === 'ISSUED') { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="certificate.emit(a.appNo)"><app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> View the certificate</button> }
                    @if (can.reject) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('reject')">Reject</button> }
                  </div>
                }
                @if (can.pay) { <p class="fnc-next-note">Test system: payments go through a stand-in gateway and no money moves.</p> }
              }
            }
          }
        </section>

        <div class="fnc-tiles">
          <div class="fnc-tile" [style.--g]="'var(' + gradeVar(a.riskGrade) + ')'">
            <span class="fnc-tile-label"><app-icon name="ri-fire-line" [size]="16"></app-icon> Risk</span>
            <strong class="fnc-tile-grade">{{ gradeText(a.riskGrade) }}</strong>
            <span class="fnc-tile-note">from use, size and people</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-money-rupee-circle-line" [size]="16"></app-icon> Fee</span>
            <strong>{{ rupees(a.fee) }}</strong>
            <span class="fnc-tile-note" [class.due]="!a.feePaidAt">{{ a.feePaidAt ? 'Paid ' + dayText(a.feePaidAt) : 'Not paid yet' }}</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-calendar-check-line" [size]="16"></app-icon> Inspection</span>
            <strong>{{ a.inspectionAt ? dayText(a.inspectionAt) : 'Not booked' }}</strong>
            <span class="fnc-tile-note">{{ a.inspectedAt ? 'Done' : a.inspectorName || 'Joint, with the fire service' }}</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-time-line" [size]="16"></app-icon> {{ a.validUntil ? 'Valid until' : 'Valid for' }}</span>
            <strong>{{ a.validUntil ? dayText(a.validUntil) : (a.kind === 'EVENT' ? 'The event' : '–') }}</strong>
            <span class="fnc-tile-note">{{ a.expiresInDays != null ? a.expiresInDays + ' days left' : 'From the day it is issued' }}</span>
          </div>
        </div>

        <section class="fnc-block" aria-labelledby="fnc-why">
          <h3 id="fnc-why" class="fnc-block-title">Why {{ gradeText(a.riskGrade).toLowerCase() }} risk</h3>
          <ul class="fnc-why">
            @for (x of a.riskReasons; track x.text) {
              <li><span>{{ x.text }}</span><span class="fnc-why-bar" [title]="'+' + x.points + ' points'"><i [style.width.%]="x.points / maxPoints(a) * 100" [style.background]="'var(' + gradeVar(a.riskGrade) + ')'"></i></span></li>
            }
          </ul>
        </section>

        <section class="fnc-block" aria-labelledby="fnc-about">
          <h3 id="fnc-about" class="fnc-block-title">The premises</h3>
          <ul class="fnc-about">
            <li><app-icon name="ri-map-pin-line" [size]="20"></app-icon><div><span>Address</span><strong>{{ a.address }}@if (a.wardNo) { · ward {{ a.wardNo }} }</strong></div></li>
            <li><app-icon name="ri-building-2-line" [size]="20"></app-icon><div><span>{{ a.occupancyEn }}</span><strong>{{ a.heightM }} m · {{ a.floors }} floors · {{ a.builtUpSqm | number: '1.0-0' }} sq m · {{ a.occupants }} people</strong></div></li>
            @if (a.hazardousStorage) { <li class="warn"><app-icon name="ri-alert-line" [size]="20"></app-icon><div><span>Hazardous storage</span><strong>{{ a.hazardousStorage }}</strong></div></li> }
            <li><app-icon name="ri-user-3-line" [size]="20"></app-icon><div><span>Applicant</span><strong>{{ a.applicantName }}@if (a.applicantMobile) { · {{ a.applicantMobile }} }</strong></div></li>
          </ul>
        </section>

        <section class="fnc-block" aria-labelledby="fnc-checks">
          <div class="fnc-block-head">
            <h3 id="fnc-checks" class="fnc-block-title">Safety checklist</h3>
            <span class="fnc-count" [class.ok]="okCount(a) === a.checklist.length && !!a.inspectedAt">{{ a.inspectedAt ? okCount(a) + ' of ' + a.checklist.length + ' in place' : a.checklist.length + ' to check' }}</span>
          </div>
          <ul class="fnc-checks">
            @for (c of a.checklist; track c.code) {
              <li [class.ok]="c.ok === true" [class.no]="c.ok === false">
                @if (mode() === 'inspect') {
                  <label class="pj-choice"><input type="checkbox" [(ngModel)]="ticks[c.code]" /><span>{{ c.en }}</span></label>
                } @else {
                  <span class="fnc-check-icon" aria-hidden="true"><app-icon [name]="c.ok === true ? 'ri-checkbox-circle-fill' : c.ok === false ? 'ri-close-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="22"></app-icon></span>
                  <span>{{ c.en }}</span><span class="pj-sr-only">{{ c.ok === true ? 'in place' : c.ok === false ? 'not in place' : 'not checked yet' }}</span>
                }
              </li>
            }
          </ul>
          @if (a.inspectionRemark && mode() !== 'inspect') { <p class="fnc-remark"><app-icon name="ri-chat-quote-line" [size]="18"></app-icon> {{ a.inspectionRemark }}</p> }
        </section>

        <section class="fnc-block" aria-labelledby="fnc-hist">
          <h3 id="fnc-hist" class="fnc-block-title">What happened</h3>
          <ol class="fnc-timeline">
            @for (e of a.events.slice().reverse(); track $index) {
              <li [class]="'ev-' + e.action"><strong>{{ actionText(e.action) }}</strong><span>{{ e.remark }}</span><span class="fnc-ev-when">{{ dateTimeText(e.at) }} · {{ e.by }}</span></li>
            }
          </ol>
        </section>
      }
    </pj-side-panel>
  `,
})
export class FncApplicationsComponent implements OnInit {
  @Input() view = '';
  readonly certificate = output<string>();
  private fnc = inject(FncService);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly open = signal<FncApplication | null>(null);
  readonly mode = signal<'' | 'schedule' | 'inspect' | 'reject'>('');
  list!: PtxRegister<FncApplication>;
  readonly stages = ['FEE_DUE', 'SCRUTINY', 'INSPECTION', 'ISSUED', 'REJECTED'];
  readonly grades = GRADES;
  ticks: { [code: string]: boolean } = {};
  when = '';
  remark = '';
  readonly statusText = statusText;
  readonly statusTone = statusTone;
  readonly gradeText = gradeText;
  readonly gradeTone = gradeTone;
  readonly kindText = kindText;
  readonly rupees = rupees;
  readonly dayText = dayText;
  readonly dateTimeText = dateTimeText;
  readonly actionText = actionText;

  ngOnInit(): void {
    const base = VIEWS[this.view] ?? {};
    this.list = new PtxRegister<FncApplication>((q) => this.fnc.get<Page<FncApplication>>('/applications', q), { status: '', grade: '', ...base },
      { status: (v: string) => statusText(v), grade: (v: string) => gradeText(v) + ' risk', view: () => 'Expiring in 60 days' } as any);
    this.list.limit.set(10);
    this.list.load();
  }

  gradeVar(g: string): string {
    return GRADE_VAR[g];
  }

  /** The stages, done, current or stopped, for the tracker at the top of the panel. */
  track(a: FncApplication): { label: string; icon: string; state: 'done' | 'now' | 'todo' | 'stop' }[] {
    const steps = [
      { label: 'Fee', icon: 'ri-money-rupee-circle-line' }, { label: 'Documents', icon: 'ri-file-search-line' },
      { label: 'Inspection', icon: 'ri-calendar-check-line' }, { label: 'Checked', icon: 'ri-clipboard-line' }, { label: 'NOC', icon: 'ri-award-line' },
    ];
    if (a.status === 'REJECTED') {
      const reached = a.inspectedAt ? 3 : a.inspectionAt ? 2 : a.feePaidAt ? 1 : 0;
      return steps.map((s, i) => ({ ...s, state: i < reached ? 'done' : i === reached ? 'stop' : 'todo' }));
    }
    const order = ['FEE_DUE', 'SCRUTINY', 'INSPECTION', 'INSPECTED', 'ISSUED'];
    const at = a.status === 'INSPECTION' && a.inspectedAt ? 3 : order.indexOf(a.status);
    return steps.map((s, i) => ({ ...s, state: a.status === 'ISSUED' || i < at ? 'done' : i === at ? 'now' : 'todo' }));
  }

  /** What has to happen next, in a sentence, with a tone and an icon. */
  next(a: FncApplication): { tone: string; icon: string; title: string; text: string } {
    const missing = a.checklist.filter((c) => c.ok === false).length;
    switch (a.status) {
      case 'FEE_DUE':
        return { tone: 'pending', icon: 'ri-wallet-3-line', title: `${rupees(a.fee)} to pay`, text: 'The application goes to the fire cell once the fee is paid.' };
      case 'SCRUTINY':
        return { tone: 'info', icon: 'ri-calendar-event-line', title: 'Book the joint inspection', text: 'Fee paid and documents in. Fix a date with the fire service.' };
      case 'INSPECTION':
        if (!a.inspectedAt) return { tone: 'info', icon: 'ri-clipboard-line', title: `Inspection on ${dateTimeText(a.inspectionAt)}`, text: `Check the ${a.checklist.length} safety measures on site and record what was found.` };
        if (missing) return { tone: 'problem', icon: 'ri-error-warning-line', title: `${missing} safety ${missing === 1 ? 'measure' : 'measures'} missing`, text: 'The NOC can be issued once every measure is in place. Inspect again after the owner fixes them.' };
        return { tone: 'done', icon: 'ri-shield-check-line', title: 'Ready to issue', text: 'Every safety measure was found in place at the inspection.' };
      case 'ISSUED':
        return { tone: 'done', icon: 'ri-award-line', title: `Fire NOC ${a.certificateNo}`, text: `Valid until ${dayText(a.validUntil)}${a.expiresInDays != null ? `, ${a.expiresInDays} days from now` : ''}.` };
      case 'REJECTED':
        return { tone: 'neutral', icon: 'ri-close-circle-line', title: 'Rejected', text: a.decisionRemark || '' };
      default:
        return { tone: 'neutral', icon: 'ri-information-line', title: statusText(a.status), text: '' };
    }
  }

  okCount(a: FncApplication): number {
    return a.checklist.filter((c) => c.ok === true).length;
  }

  maxPoints(a: FncApplication): number {
    return Math.max(1, ...a.riskReasons.map((r) => r.points));
  }

  openRow(a: FncApplication): void {
    this.mode.set('');
    this.list.open(a);
    this.open.set(a);
    this.fnc.get<FncApplication>(`/applications/${a.appNo}`).subscribe({ next: (full) => this.open.set(full) });
  }

  startInspect(a: FncApplication): void {
    this.ticks = Object.fromEntries(a.checklist.map((c) => [c.code, c.ok !== false]));
    this.remark = '';
    this.mode.set('inspect');
  }

  pay(): void {
    const a = this.open();
    if (!a) return;
    this.fnc.post<FncApplication>(`/applications/${a.appNo}/pay`).subscribe({
      next: (x) => this.done(x, `Paid ${rupees(x.fee)} (${x.feeRef}). The fire cell checks the documents next.`),
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  act(action: string): void {
    const a = this.open();
    if (!a) return;
    const body: any = { action, remark: this.remark };
    if (action === 'SCHEDULE') body.inspectionAt = new Date(this.when).toISOString();
    if (action === 'INSPECT') body.checklist = this.ticks;
    this.fnc.post<FncApplication>(`/applications/${a.appNo}/actions`, body).subscribe({
      next: (x) => {
        const text: { [k: string]: string } = {
          SCHEDULE: `Joint inspection booked for ${dateTimeText(x.inspectionAt)}.`,
          INSPECT: x.checklist.every((c) => c.ok) ? 'Inspection saved: every safety measure is in place.' : 'Inspection saved. Some measures are missing.',
          ISSUE: `Fire NOC ${x.certificateNo} issued, valid until ${dayText(x.validUntil)}.`,
          REJECT: 'Application rejected. The applicant is told why.',
        };
        this.done(x, text[action]);
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  private done(x: FncApplication, text: string): void {
    this.open.set(x);
    this.mode.set('');
    this.remark = '';
    this.when = '';
    this.notice.set({ tone: 'ok', text });
    this.list.load();
  }
}
