import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvSurvey } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText } from '../grv-utils';
import { SURVEY_STATES } from '../survey-utils';
import { GrvSurveyEditComponent } from '../parts/grv-survey-edit.component';
import { GrvSurveyFormComponent } from '../parts/grv-survey-form.component';
import { GrvSurveyResultsComponent } from '../parts/grv-survey-results.component';

/** Ward surveys (SRS GRV-FR-027): writing and opening them, asking people, and what they found. */
@Component({
  selector: 'app-grv-surveys',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, GrvSurveyEditComponent, GrvSurveyFormComponent, GrvSurveyResultsComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Ward surveys">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search surveys" placeholder="Title or number" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" [showFilters]="can('survey.view')"
          (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (can('survey.manage')) { <button type="button" class="pj-btn pj-btn-main" (click)="writing.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Write a survey</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Show">
            <select class="pj-input" (change)="r.setFilter('state', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['state']">All</option>
              @for (s of states; track s.code) { <option [value]="s.code" [selected]="r.filters()['state'] === s.code">{{ s.text }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the surveys" (retry)="r.load()" /> }
      @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Ward surveys, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Survey</th><th scope="col" class="pj-col-md">Open</th><th scope="col" class="pj-col-lg">Where</th>@if (can('survey.view')) { <th scope="col" class="pj-num">Answers</th> }<th scope="col">Status</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="5" [hideFrom]="{ md: [1], lg: [2] }"></tbody> }
            @else {
              <tbody>
                @for (s of r.rows(); track s.surveyNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.surveyNo === s.surveyNo">
                    <td><button type="button" class="pj-row-link" (click)="open(s)">{{ s.titleEn }}</button><span class="ptx-cell-note">{{ s.surveyNo }}</span></td>
                    <td class="pj-col-md">{{ dayText(s.opensOn) }} to {{ dayText(s.closesOn) }}</td>
                    <td class="pj-col-lg">{{ s.wardIds.length ? s.wardIds.length + ' wards' : 'Every ward' }}</td>
                    @if (can('survey.view')) { <td class="pj-num">{{ s.answers }}</td> }
                    <td><pj-tag [tone]="tags[s.state].tone">{{ tags[s.state].text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-survey-line" [heading]="r.narrowed() ? 'Nothing matches' : can('survey.view') ? 'No survey yet' : 'No survey is open now'">
              @if (r.narrowed()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="r.clear()">Clear the search and filters</button> }
            </pj-empty-state>
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="survey" many="surveys" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.titleEn || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as s) { <pj-tag pjPanelTag [tone]="tags[s.state].tone">{{ tags[s.state].text }}</pj-tag> }
      @if (r.panelRow(); as s) {
        @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
        @if (mode() === 'edit') { <app-grv-survey-edit [survey]="s" [wards]="access.wards" (saved)="saved()" (cancelled)="mode.set('')" /> }
        @else if (mode() === 'ask') {
          @if (recorded()) { <p class="ptx-alert ok" role="status">{{ recorded() }} recorded. Ready for the next person.</p> }
          <app-grv-survey-form [survey]="s" [access]="access" (sent)="recorded.set(recorded() + 1)" (cancelled)="doneAsking()" />
        } @else if (s.state === 'DRAFT' || !can('survey.view')) {
          @if (s.introEn) { <p>{{ s.introEn }}</p> }
          <ol class="grv-papers">@for (q of s.questions; track q.id) { <li>{{ q.en }}</li> }</ol>
        } @else { <app-grv-survey-results [surveyNo]="s.surveyNo" [version]="recorded()" /> }
      }
      <div pjPanelFoot class="pj-btn-row">
        @if (r.panelRow(); as s) {
          @if (!mode()) {
            @if (s.state === 'OPEN' && can('survey.ask')) { <button type="button" class="pj-btn pj-btn-main" (click)="recorded.set(0); mode.set('ask')">Ask someone</button> }
            @if (can('survey.manage')) {
              @if (s.state === 'DRAFT') {
                <button type="button" class="pj-btn pj-btn-main" (click)="step(s, 'open')" [disabled]="busy()">Open the survey</button>
                <button type="button" class="pj-btn pj-btn-secondary" (click)="mode.set('edit')">Change it</button>
              } @else if (s.state !== 'CLOSED') { <button type="button" class="pj-btn pj-btn-secondary" (click)="step(s, 'close')" [disabled]="busy()">Close it now</button> }
            }
          }
        }
      </div>
    </pj-side-panel>
    <pj-side-panel [open]="writing()" heading="Write a survey" (closed)="writing.set(false)">
      @if (writing()) { <app-grv-survey-edit [wards]="access.wards" (saved)="saved()" (cancelled)="writing.set(false)" /> }
    </pj-side-panel>`,
})
export class GrvSurveysComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly tags = SURVEY_STATES;
  readonly states = Object.entries(SURVEY_STATES).map(([code, s]) => ({ code, text: s.text }));
  readonly notice = signal<PtxOutcome | null>(null);
  readonly writing = signal(false);
  readonly mode = signal<'' | 'edit' | 'ask'>('');
  readonly recorded = signal(0);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly list = new PtxRegister<GrvSurvey>((q) => this.grv.get<Page<GrvSurvey>>('/surveys', q), { state: '' }, { state: (v) => SURVEY_STATES[v as GrvSurvey['state']]?.text || v });

  ngOnInit(): void {
    this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  open(s: GrvSurvey): void {
    this.mode.set('');
    this.error.set('');
    this.list.open(s);
  }

  saved(): void {
    this.writing.set(false);
    this.mode.set('');
    this.list.closePanel();
    this.notice.set({ tone: 'ok', text: 'Saved as a draft. Open it when the questions are final: they cannot be changed after that.' });
    this.list.load();
  }

  doneAsking(): void {
    this.mode.set('');
    if (this.recorded()) this.list.load();
  }

  step(s: GrvSurvey, to: 'open' | 'close'): void {
    this.busy.set(true);
    this.error.set('');
    this.grv.post<GrvSurvey>(`/surveys/${encodeURIComponent(s.surveyNo)}/${to}`).subscribe({
      next: (x) => {
        this.busy.set(false);
        this.list.closePanel();
        this.notice.set({ tone: 'ok', text: to === 'close' ? `“${x.titleEn}” is closed.` : x.state === 'OPEN' ? `“${x.titleEn}” is open: citizens can answer it now.` : `“${x.titleEn}” will open on ${dayText(x.opensOn)}.` });
        this.list.load();
      },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
