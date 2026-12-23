import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { PlanningReferral, Surrender } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { ReferralAnswerComponent, ReferralFormComponent, SurrenderFormComponent } from './dialogs/setback-forms.component';
import { feet, sqyd } from './floor-words';

const tagOf = (r: PlanningReferral): PtxTagText => (r.status === 'SENT' ? { tone: 'pending', text: 'With Town Planning' } : { tone: r.answer === 'TO_BE_REMOVED' ? 'problem' : 'done', text: r.answerText || 'Answered' });

/** Buildings nearer the road than approved, sent to Town Planning, and land given up for roads (SRS PTX-FR-016). */
@Component({
  selector: 'app-ptx-setbacks',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, ReferralFormComponent, ReferralAnswerComponent, SurrenderFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="ptx-subtabs" role="tablist" aria-label="Setbacks">
      <button type="button" role="tab" [class.active]="tab() === 'referrals'" [attr.aria-selected]="tab() === 'referrals'" (click)="show('referrals')">Town Planning</button>
      <button type="button" role="tab" [class.active]="tab() === 'land'" [attr.aria-selected]="tab() === 'land'" (click)="show('land')">Land given for roads</button>
    </div>
    @if (tab() === 'referrals') {
      <app-ptx-list [list]="list" label="Setbacks sent to Town Planning" one="referral" many="referrals" icon="ri-ruler-line" [columns]="columns" [choices]="choices" placeholder="Referral, property or address"
        emptyText="Send a building here when its measured setback is below the approved one." [heading]="heading" [panelTag]="tag" [facts]="facts">
        @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="sending.set({ upin: '' })"><app-icon name="ri-add-line" [size]="18"></app-icon> Send one</button> }
        <ng-container panelFoot>
          @if (canManage && list.panelRow()?.status === 'SENT') { <button type="button" class="pj-btn pj-btn-main" (click)="answer()">Record the answer</button> }
        </ng-container>
      </app-ptx-list>
    } @else {
      <app-ptx-list [list]="land" label="Land given for roads" one="record" many="records" icon="ri-road-map-line" [columns]="landColumns" placeholder="Number, road, property or address"
        emptyText="Record land an owner gives up when a road is widened. The site becomes smaller and the tax follows." [heading]="landHeading" [facts]="landFacts">
        @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="giving.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Record land given</button> }
      </app-ptx-list>
    }
    @if (sending(); as s) { <app-referral-form [upin]="s.upin" (closed)="sent($event)" /> }
    @if (answering(); as r) { <app-referral-answer [row]="r" (closed)="answered($event)" /> }
    @if (giving()) { <app-surrender-form (closed)="given($event)" /> }
  `,
})
export class PtxSetbacksComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private route = inject(ActivatedRoute);
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly tab = signal<'referrals' | 'land'>('referrals');
  readonly sending = signal<{ upin: string } | null>(null);
  readonly answering = signal<PlanningReferral | null>(null);
  readonly giving = signal(false);
  readonly choices: PtxChoice[] = [{ key: 'status', label: 'State', options: [{ value: 'SENT', label: 'With Town Planning' }, { value: 'ANSWERED', label: 'Answered' }] }];
  readonly list = ptxList<PlanningReferral>(inject(PtxService), '/planning-referrals', this.choices);
  readonly land = ptxList<Surrender>(inject(PtxService), '/surrenders');
  readonly columns: PtxColumn<PlanningReferral>[] = [
    { head: 'Property', text: (r) => r.upin || '', sub: (r) => r.address || '' }, { head: 'Approved', text: (r) => feet(r.approvedFt), num: true, from: 'md' }, { head: 'Measured', text: (r) => feet(r.measuredFt), num: true, from: 'md' },
    { head: 'Short by', text: (r) => feet(r.shortfallFt), num: true }, { head: 'Sent', text: (r) => dateText(r.sentAt), from: 'lg' }, { head: 'Answer', tag: tagOf },
  ];
  readonly landColumns: PtxColumn<Surrender>[] = [
    { head: 'Property', text: (s) => s.upin || '', sub: (s) => s.address || '' }, { head: 'Road', text: (s) => s.roadName }, { head: 'Land given', text: (s) => sqyd(s.areaSqyd), num: true },
    { head: 'Site now', text: (s) => sqyd(s.siteAfterSqyd), num: true, from: 'md' }, { head: 'In return', text: (s) => s.compensationText, from: 'lg' },
  ];

  ngOnInit(): void {
    this.list.load();
    const upin = this.route.snapshot.queryParamMap.get('upin');
    if (upin && this.canManage) this.sending.set({ upin });
  }

  get canManage(): boolean {
    return this.access.permissions.includes('setback.manage');
  }

  show(tab: 'referrals' | 'land'): void {
    this.tab.set(tab);
    if (tab === 'land' && !this.land.loadedAt()) this.land.load();
  }

  readonly heading = (r: PlanningReferral): string => r.upin || '';
  readonly facts = (r: PlanningReferral): PjSummaryRow[] => [
    ...fact('Number', r.referralNo, true), ...placeFacts(r), ...fact('Approved setback', feet(r.approvedFt)), ...fact('Measured setback', feet(r.measuredFt)), ...fact('Short by', feet(r.shortfallFt)),
    ...fact('What was found', r.note), ...fact('Sent', `${dateText(r.sentAt)}, by ${r.sentBy}`), ...fact('Answer', r.answerText), ...fact('Letter', r.answerRef, true), ...fact('What it says', r.answerNote), ...fact('Recorded', r.answeredAt ? `${dateText(r.answeredAt)}, by ${r.answeredBy}` : ''),
  ];
  readonly landHeading = (s: Surrender): string => `${s.upin}, ${s.roadName}`;
  readonly landFacts = (s: Surrender): PjSummaryRow[] => [
    ...fact('Number', s.surrenderNo, true), ...placeFacts(s), ...fact('Land given', sqyd(s.areaSqyd)), ...fact('Site', `${sqyd(s.siteBeforeSqyd)} before, ${sqyd(s.siteAfterSqyd)} now`), ...fact('Given on', dateText(s.surrenderedOn)),
    ...fact('In return', s.compensationText), ...fact('Reference', s.referenceNo, true), ...fact('Papers', s.documents.join(', ')), ...fact('New assessment', s.assessmentNo, true), ...fact('Recorded', `${dateText(s.recordedAt)}, by ${s.recordedBy}`),
  ];

  answer(): void {
    this.answering.set(this.list.panelRow());
    this.list.closePanel();
  }

  sent(r: PlanningReferral | null): void {
    this.sending.set(null);
    if (r) this.done(`${r.upin} is sent to Town Planning as ${r.referralNo}.`);
  }

  answered(r: PlanningReferral | null): void {
    this.answering.set(null);
    if (r) this.done(`${r.referralNo}: ${r.answerText?.toLowerCase()}.${r.assessmentNo ? ` The setback penalty has ended and the tax was worked out again as ${r.assessmentNo}.` : ''}`);
  }

  given(s: Surrender | null): void {
    this.giving.set(false);
    if (!s) return;
    this.outcome.set({ tone: 'ok', text: `${s.surrenderNo}: the site of ${s.upin} is now ${sqyd(s.siteAfterSqyd)}.${s.assessmentNo ? ` The tax was worked out again as ${s.assessmentNo}.` : ''}` });
    this.land.load();
  }

  private done(text: string): void {
    this.outcome.set({ tone: 'ok', text });
    this.list.load();
  }
}
