import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvSuggestion, GrvSuggestionOutcome } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, dueText, grvErrorText } from '../grv-utils';
import { OUTCOMES } from '../survey-utils';

/** Suggestions from citizens (SRS GRV-FR-027): send each to its department, and answer it with a reason. */
@Component({
  selector: 'app-grv-suggestions',
  standalone: true,
  imports: [...PJ_UI, FormsModule, PtxOutcomeComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Suggestions">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search suggestions" placeholder="Words in it, or its number" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()"
          (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Show">
            <select class="pj-input" (change)="r.setFilter('state', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['state']">All</option>
              <option value="waiting" [selected]="r.filters()['state'] === 'waiting'">To be answered</option>
              <option value="answered" [selected]="r.filters()['state'] === 'answered'">Answered</option>
            </select>
          </pj-field>
          <pj-field label="Answer">
            <select class="pj-input" (change)="r.setFilter('outcome', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['outcome']">Any</option>
              @for (o of outcomes; track o.code) { <option [value]="o.code" [selected]="r.filters()['outcome'] === o.code">{{ o.en }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the suggestions" (retry)="r.load()" /> }
      @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Suggestions, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Suggestion</th><th scope="col" class="pj-col-md">Department</th><th scope="col" class="pj-col-lg">Received</th><th scope="col" class="pj-col-md">Answer by</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [1, 3], lg: [2] }"></tbody> }
            @else {
              <tbody>
                @for (t of r.rows(); track t.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === t.id">
                    <td><button type="button" class="pj-row-link" (click)="open(t)">{{ short(t.description) }}</button><span class="ptx-cell-note">{{ t.ticketNo }}</span></td>
                    <td class="pj-col-md">{{ t.departmentEn }}</td>
                    <td class="pj-col-lg">{{ dayText(t.createdAt) }}</td>
                    <td class="pj-col-md" [class.grv-late]="t.late">{{ t.reply ? '–' : dueText(t) }}</td>
                    <td><pj-tag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-lightbulb-line" [heading]="r.narrowed() ? 'Nothing matches' : 'No suggestion yet'" [text]="r.narrowed() ? '' : 'Citizens send them from “Have your say”.'">
              @if (r.narrowed()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="r.clear()">Clear the search and filters</button> }
            </pj-empty-state>
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="suggestion" many="suggestions" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" heading="Suggestion" (closed)="r.closePanel()">
      @if (r.panelRow(); as t) { <pj-tag pjPanelTag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag> }
      @if (r.panelRow(); as t) {
        <p class="grv-article-text">{{ t.description }}</p>
        <pj-summary-list [rows]="facts()" />
        @if (t.reply; as x) { <section class="ptx-block"><h3>{{ tag(t).text }}</h3><p class="grv-article-text">{{ x.text }}</p><p class="ptx-cell-note">{{ x.byName }}, {{ dayText(x.at) }}</p></section> }
        @if (mode()) {
          <div class="grv-form">
            @if (mode() === 'reply') {
              <fieldset class="pj-choices">
                <legend>What will the city do?</legend>
                @for (o of outcomes; track o.code) { <label class="pj-choice"><input type="radio" name="sg-outcome" [value]="o.code" [(ngModel)]="f.outcome" /><span>{{ o.en }}</span></label> }
              </fieldset>
              <pj-field label="What to tell the citizen" hint="What will be done and when, or why not"><textarea class="pj-input" rows="4" maxlength="2000" [(ngModel)]="f.text"></textarea></pj-field>
            } @else {
              <pj-field label="Department"><select class="pj-input" [(ngModel)]="f.departmentCode"><option value="">Choose</option>@for (d of departments(); track d.code) { <option [value]="d.code">{{ d.nameEn }}</option> }</select></pj-field>
              <pj-field label="Note to them" [optional]="true"><textarea class="pj-input" rows="2" maxlength="500" [(ngModel)]="f.text"></textarea></pj-field>
            }
            @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
            <div class="pj-btn-row">
              <button type="button" class="pj-btn pj-btn-main" (click)="send(t)" [disabled]="busy()" [attr.aria-busy]="busy()">{{ mode() === 'reply' ? 'Send the answer' : 'Send it on' }}</button>
              <button type="button" class="pj-btn pj-btn-tertiary" (click)="mode.set('')" [disabled]="busy()">Cancel</button>
            </div>
          </div>
        }
      }
      <div pjPanelFoot class="pj-btn-row">
        @if (r.panelRow()?.mayReply && !mode()) {
          <button type="button" class="pj-btn pj-btn-main" (click)="start('reply')">Answer it</button>
          @if (access.permissions.includes('ticket.transfer')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="start('send')">Send to another department</button> }
        }
      </div>
    </pj-side-panel>`,
})
export class GrvSuggestionsComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly dueText = dueText;
  readonly outcomes = OUTCOMES;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly mode = signal<'' | 'reply' | 'send'>('');
  readonly busy = signal(false);
  readonly error = signal('');
  f = { outcome: '' as GrvSuggestionOutcome | '', text: '', departmentCode: '' };
  readonly list = new PtxRegister<GrvSuggestion>((q) => this.grv.get<Page<GrvSuggestion>>('/suggestions', q), { state: '', outcome: '' }, {
    state: (v) => (v === 'waiting' ? 'To be answered' : 'Answered'), outcome: (v) => OUTCOMES.find((o) => o.code === v)?.en || v,
  });
  readonly facts = computed<PjSummaryRow[]>(() => {
    const t = this.list.panelRow();
    return t ? [{ label: 'Number', value: t.ticketNo }, { label: 'From', value: t.complainantName || 'Not given' }, { label: 'Received', value: dayText(t.createdAt) }, { label: 'With', value: t.departmentEn }] : [];
  });

  ngOnInit(): void {
    this.list.setFilter('state', 'waiting');
  }

  departments() {
    return this.access.departments.filter((d) => d.isActive && d.code !== this.list.panelRow()?.departmentCode);
  }

  short(text: string): string {
    return text.length > 90 ? `${text.slice(0, 88).trimEnd()}…` : text;
  }

  tag(t: GrvSuggestion): { tone: 'done' | 'info' | 'pending' | 'problem' | 'neutral'; text: string } {
    const o = OUTCOMES.find((x) => x.code === t.reply?.outcome);
    if (o) return { tone: o.tone, text: o.en };
    return t.mayReply || ['OPEN', 'ASSIGNED', 'IN_PROGRESS', 'REOPENED'].includes(t.status) ? { tone: 'pending', text: 'To be answered' } : { tone: 'neutral', text: 'Closed' };
  }

  open(t: GrvSuggestion): void {
    this.mode.set('');
    this.list.open(t);
  }

  start(mode: 'reply' | 'send'): void {
    this.f = { outcome: '', text: '', departmentCode: '' };
    this.error.set('');
    this.mode.set(mode);
  }

  send(t: GrvSuggestion): void {
    const f = this.f;
    const reply = this.mode() === 'reply';
    const missing = reply ? (!f.outcome ? 'Choose what the city will do.' : f.text.trim().length < 10 ? 'Tell the citizen what will be done, or why not.' : '') : !f.departmentCode ? 'Choose the department.' : '';
    this.error.set(missing);
    if (missing) return;
    this.busy.set(true);
    this.grv.post<GrvSuggestion>(`/suggestions/${encodeURIComponent(t.ticketNo)}/${reply ? 'reply' : 'send'}`, reply ? { outcome: f.outcome, text: f.text.trim() } : { departmentCode: f.departmentCode, note: f.text.trim() || null }).subscribe({
      next: (x) => {
        this.busy.set(false);
        this.mode.set('');
        this.list.closePanel();
        this.notice.set({ tone: 'ok', text: reply ? `${x.ticketNo} is answered, and the citizen is told by SMS.` : `${x.ticketNo} is now with ${x.departmentEn}.` });
        this.list.load();
      },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
