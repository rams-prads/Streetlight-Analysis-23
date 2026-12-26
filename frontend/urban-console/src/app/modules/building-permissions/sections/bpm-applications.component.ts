import { Component, Input, OnInit, inject, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { BpmService } from '../../../core/services/bpm.service';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import {
  BpmApplication, BpmSetup, ROUTES, ROUTE_VAR, STATUSES, actionText, bpmNext, bpmTrack, dateTimeText, dayText, errorText, routeIcon, routeText, rupees, sqm,
  statusText, statusTone,
} from '../bpm-utils';
import { BpmCompletionComponent } from '../dialogs/bpm-completion.component';
import { BpmCaseComponent } from '../parts/bpm-case.component';
import { revokeAsk, stepButtons } from '../bpm-steps';

const VIEW_TEXT: { [v: string]: string } = {
  due: 'Decide this week', deemed: 'Approved by law', postcheck: 'Instant permits to verify', construction: 'Under construction', appeals: 'Appeals to decide', mortgage: 'Mortgage deeds to check',
};
const VIEWS: { [v: string]: { [k: string]: string } } = {
  '': {}, scrutiny: { status: 'SCRUTINY' }, inspection: { status: 'INSPECTION' }, due: { view: 'due' }, deemed: { view: 'deemed' },
  postcheck: { view: 'postcheck' }, construction: { view: 'construction' }, appeals: { view: 'appeals' }, mortgage: { view: 'mortgage' },
};

/**
 * Every building permission application (BPM-B01..B15): search, filter by stage and route, and open one in the record panel to
 * see the plan check, the NOCs, the site inspection and the construction stages, and to take the next step: pay, book and record
 * the site visit, record an NOC, approve or reject, start work, inspect a stage, issue the occupancy certificate or revoke.
 */
@Component({
  selector: 'app-bpm-applications',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, PtxOutcomeComponent, IconComponent, AskDialogComponent, BpmCompletionComponent, BpmCaseComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Building permission applications">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search applications" placeholder="Application or permit number, project, address, survey number or applicant" [(query)]="r.search"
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
          <pj-field label="Route">
            <select class="pj-input" (change)="r.setFilter('route', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['route']">Any route</option>
              @for (x of routes; track x) { <option [value]="x" [selected]="r.filters()['route'] === x">{{ routeText(x) }}</option> }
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
            <caption class="pj-sr-only">Building permission applications, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Project and application</th><th scope="col">Route</th><th scope="col" class="pj-col-md">Building</th>
              <th scope="col" class="pj-col-md">Fee</th><th scope="col">Stage</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [2, 3], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (a of r.rows(); track a.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === a.id">
                    <td><button type="button" class="pj-row-link" (click)="openRow(a)">{{ a.projectName }}</button>
                      <span class="pj-cell-sub pj-mono">{{ a.appNo }}</span></td>
                    <td><span class="fnc-grade"><i [style.background]="'var(' + routeVar(a.route) + ')'"></i>{{ routeText(a.route) }}</span></td>
                    <td class="pj-col-md">{{ a.useEn }}<span class="ptx-cell-note">{{ a.heightM }} m · {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }} · {{ sqm(a.builtUpSqm) }}</span></td>
                    <td class="pj-col-md pj-num">{{ rupees(a.fee) }}</td>
                    <td><pj-tag [tone]="statusTone(a)">{{ statusText(a.status) }}</pj-tag>
                      @if (a.daysLeft != null) { <span class="ptx-cell-note" [class.bpm-late]="a.daysLeft <= 7">{{ a.daysLeft <= 0 ? 'approved by law next' : a.daysLeft + ' days left' }}</span> }
                      @if (a.deemed && a.status === 'APPROVED') { <span class="ptx-cell-note bpm-late">approved by law</span> }
                      @if (a.postCheckDue) { <span class="ptx-cell-note bpm-late">verify by {{ dayText(a.postCheckBy) }}</span> }
                      @if (a.penaltyDue > 0) { <span class="ptx-cell-note bpm-late">{{ rupees(a.penaltyDue) }} to pay</span> }
                      @if (a.shortfall?.state === 'OPEN') { <span class="ptx-cell-note">with the applicant</span> }
                      @if (a.objectionsOpen) { <span class="ptx-cell-note bpm-late">objection to answer</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-home-gear-line" heading="No applications match" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="application" many="applications"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="open()?.projectName || ''" (closed)="r.closePanel()">
      @if (open(); as a) { <pj-tag pjPanelTag [tone]="statusTone(a)">{{ statusText(a.status) }}</pj-tag> }
      @if (open(); as a) {
        <p class="fnc-p-ref"><span class="pj-mono">{{ a.appNo }}</span> · {{ routeText(a.route) }} · received {{ dayText(a.createdAt) }}</p>

        <ol class="fnc-track" aria-label="Progress">
          @for (s of track(a); track s.label) {
            <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stop]="s.state === 'stop'">
              <span class="fnc-track-dot" aria-hidden="true"><app-icon [name]="s.state === 'done' ? 'ri-check-line' : s.state === 'stop' ? 'ri-close-line' : s.icon" [size]="16"></app-icon></span>
              <span class="fnc-track-label">{{ s.label }}</span>
            </li>
          }
        </ol>

        <section [class]="'fnc-next tone-' + next(a).tone" aria-labelledby="bpm-next-title">
          <div class="fnc-next-head">
            <span class="fnc-next-icon"><app-icon [name]="next(a).icon" [size]="26"></app-icon></span>
            <div>
              <span class="fnc-next-kicker">Next step</span>
              <h3 id="bpm-next-title">{{ next(a).title }}</h3>
              <p>{{ next(a).text }}</p>
            </div>
          </div>
          @if (a.can; as can) {
            @switch (mode()) {
              @case ('schedule') {
                <pj-field label="Date and time of the site inspection"><input class="pj-input" type="datetime-local" [(ngModel)]="when" /></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="!when" (click)="act('SCHEDULE')">Book the site visit</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @case ('inspect') {
                <p class="fnc-next-note">Tick each check that was in order, in the site and documents list below.</p>
                <pj-field label="What was seen on site (optional)"><textarea class="pj-input" rows="2" [(ngModel)]="remark"></textarea></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('INSPECT')">Save the inspection</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @case ('stage') {
                <pj-field [label]="(a.nextStage?.measures === 'groundCover' ? 'Footprint' : 'Built-up area') + ' measured on site (sq m)'"
                  [hint]="'The plan allows ' + sqm(a.nextStage?.measures === 'groundCover' ? a.groundCoverSqm : a.builtUpSqm) + '; up to 5% more is tolerated'">
                  <input class="pj-input short" type="number" min="1" step="any" [(ngModel)]="measured" />
                </pj-field>
                <pj-field label="Remark (optional)"><textarea class="pj-input" rows="2" [(ngModel)]="remark"></textarea></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main fnc-big" [disabled]="!measured" (click)="act('STAGE')">Save the {{ a.nextStage?.en?.toLowerCase() }} check</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @case ('reject') {
                <pj-field label="Why it is rejected (the owner reads this)"><textarea class="pj-input" rows="2" [(ngModel)]="remark"></textarea></pj-field>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-danger fnc-big" [disabled]="!remark.trim()" (click)="act('REJECT')">Reject the application</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')">Cancel</button></div>
              }
              @default {
                <div class="pj-btn-row">
                  @if (can.pay) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="pay()"><app-icon name="ri-secure-payment-line" [size]="20"></app-icon> Pay {{ rupees(a.status === 'FEE_DUE' ? a.fee : a.penaltyDue) }}</button> }
                  @if (can.oc) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('OC')"><app-icon name="ri-home-smile-line" [size]="20"></app-icon> {{ certificateText(a) }}</button> }
                  @for (b of steps(a); track b.text) { <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="b.main" [class.pj-btn-secondary]="!b.main" (click)="b.complete ? finishing.set(a) : asking.set(b.ask!())"><app-icon [name]="b.icon" [size]="20"></app-icon> {{ b.text }}</button> }
                  @if (can.approve) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('APPROVE')"><app-icon name="ri-file-shield-2-line" [size]="20"></app-icon> Issue the building permit</button> }
                  @if (can.schedule) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="mode.set('schedule')"><app-icon name="ri-calendar-event-line" [size]="20"></app-icon> Book the site visit</button> }
                  @if (can.inspect) { <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!a.inspectedAt" [class.pj-btn-secondary]="!!a.inspectedAt" (click)="startInspect(a)"><app-icon name="ri-clipboard-line" [size]="20"></app-icon> {{ a.inspectedAt ? 'Inspect again' : 'Record the site visit' }}</button> }
                  @if (can.commence) { <button type="button" class="pj-btn pj-btn-main fnc-big" (click)="act('COMMENCE')"><app-icon name="ri-hammer-line" [size]="20"></app-icon> Record work started</button> }
                  @if (can.stage) { <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="!can.inspectFinished" [class.pj-btn-secondary]="can.inspectFinished" (click)="startStage()"><app-icon name="ri-ruler-2-line" [size]="20"></app-icon> Inspect the {{ a.nextStage?.en?.toLowerCase() }}</button> }
                  @if (a.permitNo) { <button type="button" class="pj-btn pj-btn-secondary fnc-big" (click)="permit.emit(a.appNo)"><app-icon name="ri-file-text-line" [size]="20"></app-icon> {{ hasCertificate(a) ? 'View the certificates' : 'View the permit' }}</button> }
                  @if (can.reject) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('reject')">Reject</button> }
                  @if (can.postcheck) { <button type="button" class="pj-btn pj-btn-secondary fnc-big" (click)="act('POSTCHECK')"><app-icon name="ri-search-eye-line" [size]="20"></app-icon> Plan verified on site</button> }
                  @if (can.revoke) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(revokeAsk(a))">Revoke the permit</button> }
                </div>
                @if (can.pay) { <p class="fnc-next-note">Test system: payments go through a stand-in gateway and no money moves.</p> }
              }
            }
          }
        </section>

        <div class="fnc-tiles">
          <div class="fnc-tile" [style.--g]="'var(' + routeVar(a.route) + ')'">
            <span class="fnc-tile-label"><app-icon [name]="routeIcon(a.route)" [size]="16"></app-icon> Route</span>
            <strong class="fnc-tile-grade">{{ routeText(a.route) }}</strong>
            <span class="fnc-tile-note">from plot size and height</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-money-rupee-circle-line" [size]="16"></app-icon> Fee</span>
            <strong>{{ rupees(a.fee) }}</strong>
            <span class="fnc-tile-note" [class.due]="!a.feePaidAt">{{ a.feePaidAt ? 'Paid ' + dayText(a.feePaidAt) : 'Not paid yet' }}</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-layout-4-line" [size]="16"></app-icon> Plot</span>
            <strong>{{ sqm(a.plotSqm) }}</strong>
            <span class="fnc-tile-note">{{ a.zoneEn }} zone · {{ a.roadWidthM }} m road</span>
          </div>
          <div class="fnc-tile">
            <span class="fnc-tile-label"><app-icon name="ri-building-line" [size]="16"></app-icon> Building</span>
            <strong>{{ a.heightM }} m · {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }}</strong>
            <span class="fnc-tile-note">{{ sqm(a.builtUpSqm) }} built up</span>
          </div>
        </div>

        @if (a.planning; as pl) {
          <section class="fnc-block" aria-labelledby="bpm-plan">
            <h3 id="bpm-plan" class="fnc-block-title">On the city's plan</h3>
            <p class="bpm-why">{{ pl.headline }}.@if (pl.approximate) { The map is approximate here. }</p>
            @if (pl.doubts.length) { <ul class="bpm-doubts">@for (d of pl.doubts; track d) { <li><app-icon name="ri-error-warning-line" [size]="18"></app-icon><span>{{ d }}</span></li> }</ul> }
          </section>
        }

        <section class="fnc-block" aria-labelledby="bpm-check">
          <div class="fnc-block-head">
            <h3 id="bpm-check" class="fnc-block-title">Plan check</h3>
            <span class="fnc-count" [class.ok]="a.scrutinyOk">{{ passed(a) }} of {{ a.scrutiny.length }} rules met</span>
          </div>
          <ul class="bpm-rules">
            @for (x of a.scrutiny; track x.code) {
              <li [class.no]="!x.ok">
                <app-icon [name]="x.ok ? 'ri-checkbox-circle-fill' : 'ri-close-circle-fill'" [size]="20"></app-icon>
                <span class="bpm-rule-en">{{ x.en }}<small>needs {{ x.required }}</small></span>
                <strong>{{ x.proposed }}</strong>
              </li>
            }
          </ul>
        </section>

        <app-bpm-case [a]="a" (ask)="asking.set($event)" />

        @if (a.route === 'SINGLE_WINDOW') {
          <section class="fnc-block" aria-labelledby="bpm-site">
            <div class="fnc-block-head">
              <h3 id="bpm-site" class="fnc-block-title">Site and documents</h3>
              <span class="fnc-count" [class.ok]="okCount(a) === a.checklist.length && !!a.inspectedAt">{{ a.inspectedAt ? okCount(a) + ' of ' + a.checklist.length + ' in order' : a.checklist.length + ' to check' }}</span>
            </div>
            <ul class="fnc-checks">
              @for (c of a.checklist; track c.code) {
                <li [class.ok]="c.ok === true" [class.no]="c.ok === false">
                  @if (mode() === 'inspect') {
                    <label class="pj-choice"><input type="checkbox" [(ngModel)]="ticks[c.code]" /><span>{{ c.en }}</span></label>
                  } @else {
                    <span class="fnc-check-icon" aria-hidden="true"><app-icon [name]="c.ok === true ? 'ri-checkbox-circle-fill' : c.ok === false ? 'ri-close-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="22"></app-icon></span>
                    <span>{{ c.en }}</span><span class="pj-sr-only">{{ c.ok === true ? 'in order' : c.ok === false ? 'not in order' : 'not checked yet' }}</span>
                  }
                </li>
              }
            </ul>
            @if (a.inspectionRemark && mode() !== 'inspect') { <p class="fnc-remark"><app-icon name="ri-chat-quote-line" [size]="18"></app-icon> {{ a.inspectionRemark }}</p> }
          </section>
        }

        @if (a.permitNo) {
          <section class="fnc-block" aria-labelledby="bpm-build">
            <h3 id="bpm-build" class="fnc-block-title">Construction</h3>
            <ol class="bpm-stages">
              <li [class.done]="!!a.commencedAt"><app-icon [name]="a.commencedAt ? 'ri-checkbox-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="20"></app-icon>
                <span><strong>Work started</strong><small>{{ a.commencedAt ? dayText(a.commencedAt) : 'Waiting for the commencement notice' }}</small></span></li>
              @for (st of a.stages; track st.stage) {
                <li [class.done]="st.ok" [class.no]="!st.ok"><app-icon [name]="st.ok ? 'ri-checkbox-circle-fill' : 'ri-error-warning-fill'" [size]="20"></app-icon>
                  <span><strong>{{ st.en }}</strong><small>{{ dayText(st.at) }} · measured {{ sqm(st.measuredSqm) }} against {{ sqm(st.approvedSqm) }} approved</small>
                    @if (st.remark) { <small>{{ st.remark }}</small> }</span>
                  <b class="bpm-dev" [class.no]="!st.ok">{{ st.deviationPct > 0 ? '+' : '' }}{{ st.deviationPct }}%</b></li>
              }
              @if (a.nextStage && a.status === 'CONSTRUCTION') {
                <li><app-icon name="ri-checkbox-blank-circle-line" [size]="20"></app-icon><span><strong>{{ a.nextStage.en }}</strong><small>Not inspected yet</small></span></li>
              }
              <li [class.done]="!!a.ocNo"><app-icon [name]="a.ocNo ? 'ri-checkbox-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="20"></app-icon>
                <span><strong>Occupancy certificate</strong><small>{{ a.ocNo ? a.ocNo + ' · ' + dayText(a.ocIssuedAt) : 'After the finished building is inspected' }}</small></span></li>
            </ol>
            @if (a.penalty) {
              <p class="bpm-penalty" [class.paid]="!(a.penaltyDue > 0)"><app-icon name="ri-scales-3-line" [size]="18"></app-icon>
                {{ rupees(a.penalty) }} charged for building more than the plan, {{ a.penaltyDue > 0 ? rupees(a.penaltyDue) + ' not paid yet' : 'paid ' + dayText(a.penaltyPaidAt) }}</p>
            }
          </section>
        }

        <section class="fnc-block" aria-labelledby="bpm-fee">
          <h3 id="bpm-fee" class="fnc-block-title">Fees</h3>
          <ul class="bpm-fees">
            @for (f of a.feeLines; track f.en) { <li><span>{{ f.en }}<small>{{ f.basis }}</small></span><strong>{{ rupees(f.amount) }}</strong></li> }
            <li class="total"><span>Total</span><strong>{{ rupees(a.fee) }}</strong></li>
          </ul>
        </section>

        <section class="fnc-block" aria-labelledby="bpm-about">
          <h3 id="bpm-about" class="fnc-block-title">The site and the plan</h3>
          <ul class="fnc-about">
            <li><app-icon name="ri-map-pin-line" [size]="20"></app-icon><div><span>Address</span><strong>{{ a.address }}@if (a.wardNo) { · ward {{ a.wardNo }} }@if (a.surveyNo) { · {{ a.surveyNo }} }</strong></div></li>
            <li><app-icon name="ri-building-2-line" [size]="20"></app-icon><div><span>{{ a.useEn }}</span><strong>{{ sqm(a.groundCoverSqm) }} footprint · {{ a.cellars ? a.cellars + ' cellar · ' : '' }}{{ a.parkingSlots }} parking</strong></div></li>
            <li><app-icon name="ri-expand-diagonal-line" [size]="20"></app-icon><div><span>Setbacks</span><strong>front {{ a.setbackFrontM }} m · rear {{ a.setbackRearM }} m · sides {{ a.setbackSideM }} m</strong></div></li>
            @if (a.nearWaterBody) { <li class="warn"><app-icon name="ri-drop-line" [size]="20"></app-icon><div><span>Near water</span><strong>Within the buffer of a lake or nala</strong></div></li> }
            @if (a.architectName) { <li><app-icon name="ri-pencil-ruler-2-line" [size]="20"></app-icon><div><span>Architect</span><strong>{{ a.architectName }}@if (a.architectLicence) { · {{ a.architectLicence }} }</strong></div></li> }
            <li><app-icon name="ri-user-3-line" [size]="20"></app-icon><div><span>Owner</span><strong>{{ a.applicantName }}@if (a.applicantMobile) { · {{ a.applicantMobile }} }</strong></div></li>
          </ul>
        </section>

        <section class="fnc-block" aria-labelledby="bpm-hist">
          <h3 id="bpm-hist" class="fnc-block-title">What happened</h3>
          <ol class="fnc-timeline">
            @for (e of a.events.slice().reverse(); track $index) {
              <li [class]="'ev-' + e.action"><strong>{{ actionText(e.action) }}</strong><span>{{ e.remark }}</span><span class="fnc-ev-when">{{ dateTimeText(e.at) }} · {{ e.by }}</span></li>
            }
          </ol>
        </section>
      }
      <!-- inside the panel: an open panel makes everything outside it unreachable -->
      @if (asking(); as q) { <pj-ask [ask]="q" [api]="bpm.at(open()?.appNo || '')" (closed)="answered($event)" /> }
      @if (finishing(); as f) { <app-bpm-completion [a]="f" (closed)="answered($event)" /> }
    </pj-side-panel>
  `,
})
export class BpmApplicationsComponent implements OnInit {
  @Input() view = '';
  /** One application to open straight away, when another page sent the person here. */
  @Input() openNo = '';
  readonly permit = output<string>();
  readonly bpm = inject(BpmService);
  readonly setup = signal<BpmSetup | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly finishing = signal<BpmApplication | null>(null);
  readonly revokeAsk = revokeAsk;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly open = signal<BpmApplication | null>(null);
  readonly mode = signal<'' | 'schedule' | 'inspect' | 'stage' | 'reject'>('');
  list!: PtxRegister<BpmApplication>;
  readonly stages = STATUSES;
  readonly routes = ROUTES;
  ticks: { [code: string]: boolean } = {};
  when = '';
  remark = '';
  measured: number | null = null;
  readonly statusText = statusText;
  readonly statusTone = statusTone;
  readonly routeText = routeText;
  readonly routeIcon = routeIcon;
  readonly rupees = rupees;
  readonly sqm = sqm;
  readonly dayText = dayText;
  readonly dateTimeText = dateTimeText;
  readonly actionText = actionText;

  ngOnInit(): void {
    const base = VIEWS[this.view] ?? {};
    this.list = new PtxRegister<BpmApplication>((q) => this.bpm.get<Page<BpmApplication>>('/applications', q), { status: '', route: '', ...base },
      { status: (v: string) => statusText(v), route: (v: string) => routeText(v),
        view: (v: string) => VIEW_TEXT[v] || v } as any);
    this.list.limit.set(10);
    this.bpm.get<BpmSetup>('/setup').subscribe({ next: (s) => this.setup.set(s), error: () => undefined });
    if (this.openNo) {
      this.list.search.set(this.openNo);
      this.bpm.get<BpmApplication>(`/applications/${encodeURIComponent(this.openNo)}`).subscribe({ next: (a) => this.openRow(a), error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }) });
    }
    this.list.load();
  }

  steps(a: BpmApplication) {
    const s = this.setup();
    return s ? stepButtons(a, s) : [];
  }

  hasCertificate(a: BpmApplication): boolean {
    return !!a.ocNo || a.completions.some((c) => c.state === 'ISSUED');
  }

  certificateText(a: BpmApplication): string {
    const c = a.completions.find((x) => x.state === 'READY');
    return c?.kind === 'PART' ? `Issue the certificate for ${c.partName}` : 'Issue the occupancy certificate';
  }

  /** After a form: the application as it now stands, or as fetched again when the answer was about something else. */
  answered(done: { text: string; answer: any } | null): void {
    this.asking.set(null);
    this.finishing.set(null);
    if (!done) return;
    this.done(done.answer?.appNo && done.answer?.events ? done.answer : this.open()!, done.text);
    this.refresh();
  }

  /** Receipts and refunds come only with one application, so it is read again after every step. */
  private refresh(): void {
    const no = this.open()?.appNo;
    if (no) this.bpm.get<BpmApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({ next: (x) => { if (this.open()?.appNo === no) this.open.set(x); }, error: () => undefined });
  }

  routeVar(r: string): string {
    return ROUTE_VAR[r];
  }

  track(a: BpmApplication) {
    return bpmTrack(a);
  }

  next(a: BpmApplication) {
    return bpmNext(a);
  }

  passed(a: BpmApplication): number {
    return a.scrutiny.filter((x) => x.ok).length;
  }

  okCount(a: BpmApplication): number {
    return a.checklist.filter((c) => c.ok === true).length;
  }

  openRow(a: BpmApplication): void {
    this.mode.set('');
    this.list.open(a);
    this.open.set(a);
    this.bpm.get<BpmApplication>(`/applications/${a.appNo}`).subscribe({ next: (full) => this.open.set(full) });
  }

  startInspect(a: BpmApplication): void {
    this.ticks = Object.fromEntries(a.checklist.map((c) => [c.code, c.ok === true]));
    this.remark = '';
    this.mode.set('inspect');
  }

  startStage(): void {
    this.measured = null;
    this.remark = '';
    this.mode.set('stage');
  }

  pay(): void {
    const a = this.open();
    if (!a) return;
    const penalty = a.status !== 'FEE_DUE' && a.penaltyDue;
    this.bpm.post<BpmApplication>(`/applications/${a.appNo}/pay`).subscribe({
      next: (x) => {
        this.done(x, penalty ? `${rupees(penalty)} paid.` : x.permitNo ? `Paid ${rupees(x.fee)}. Permit ${x.permitNo} issued straight away.` : `Paid ${rupees(x.fee)}. The plan goes to scrutiny next.`);
        this.refresh();
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  act(action: string): void {
    const a = this.open();
    if (!a) return;
    const body: any = { action, remark: this.remark };
    if (action === 'SCHEDULE') body.inspectionAt = new Date(this.when).toISOString();
    if (action === 'INSPECT') body.checklist = this.ticks;
    if (action === 'STAGE') body.measuredSqm = Number(this.measured);
    this.bpm.post<BpmApplication>(`/applications/${a.appNo}/actions`, body).subscribe({
      next: (x) => {
        const last = x.stages[x.stages.length - 1], had = new Set(a.completions.filter((c) => c.state === 'ISSUED').map((c) => c.id));
        const issued = x.completions.find((c) => c.state === 'ISSUED' && !had.has(c.id));
        const text: { [k: string]: string } = {
          SCHEDULE: `Site inspection booked for ${dateTimeText(x.inspectionAt)}.`,
          INSPECT: x.checklist.every((c) => c.ok) ? 'Site visit saved: everything is in order.' : 'Site visit saved. Some checks failed.',
          APPROVE: `Building permit ${x.permitNo} issued, valid until ${dayText(x.validUntil)}.`,
          REJECT: 'Application rejected. The owner is told why.',
          COMMENCE: 'Work start recorded. Stage inspections follow.',
          STAGE: last?.ok ? `${last.en} matches the plan (${last.deviationPct}%).` : `${last?.en}: ${last?.deviationPct}% over the plan. Penalty ${rupees(last?.penalty)}.`,
          OC: x.ocNo ? `Occupancy certificate ${x.ocNo} issued.` : `Certificate ${issued?.certificateNo} issued for ${issued?.partName}.`,
          POSTCHECK: 'Self-certified plan verified on site.',
        };
        this.done(x, text[action]);
        this.refresh();
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  private done(x: BpmApplication, text: string): void {
    this.open.set(x);
    this.mode.set('');
    this.remark = '';
    this.when = '';
    this.notice.set({ tone: x.status === 'CONSTRUCTION' && x.penaltyDue > 0 ? 'error' : 'ok', text });
    this.list.load();
  }
}
