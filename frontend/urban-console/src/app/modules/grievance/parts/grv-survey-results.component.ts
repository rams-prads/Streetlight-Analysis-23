import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvSurveyComment, GrvSurveyResults } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { HAPPINESS, plural } from '../grv-utils';

/** What a survey found (SRS GRV-FR-027): the score, each question, each ward and what people wrote. Too few answers show no score. */
@Component({
  selector: 'app-grv-survey-results',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    @if (failed()) { <pj-error-state heading="We could not load the results" (retry)="load()" /> }
    @else if (data(); as d) {
      @if (d.wards.length) {
        <pj-field label="Show">
          <select class="pj-input" (change)="ward.set($any($event.target).value)">
            <option value="">Every ward asked</option>
            @for (w of d.wards; track w.wardId) { @if (w.score !== null) { <option [value]="w.wardId">Ward {{ w.wardNumber }} · {{ w.wardName }}</option> } }
          </select>
        </pj-field>
      }
      @if (d.score !== null) { <p class="grv-score"><b>{{ d.score }}</b> out of 100, from {{ plural(d.shown, 'answer') }}</p> }
      @else { <p class="ptx-muted">{{ plural(d.shown, 'answer') }} so far. The score shows once {{ d.leastAnswers }} people have answered.</p> }
      @for (q of d.results; track q.id) {
        <section class="ptx-block">
          <h3>{{ q.en }}</h3>
          <div class="grv-hbars">
            @for (c of q.counts; track c.key) {
              <div class="grv-hbar"><span class="grv-hbar-label" [title]="optionText(q.options, c.key)">{{ optionText(q.options, c.key) }}</span><span class="grv-hbar-track" aria-hidden="true"><span [style.--w]="d.shown ? c.count / d.shown : 0"></span></span><b>{{ c.count }}</b></div>
            }
          </div>
        </section>
      }
      @if (d.wards.length) {
        <section class="ptx-block">
          <h3>Ward by ward</h3>
          <table class="pj-table"><caption class="pj-sr-only">Score and answers in each ward, the lowest score first</caption>
            <thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">Score</th><th scope="col" class="pj-num">Answers</th></tr></thead>
            <tbody>@for (w of d.wards; track w.wardId) { <tr><td>{{ w.wardNumber }} · {{ w.wardName }}</td><td class="pj-num">{{ w.score ?? 'Too few' }}</td><td class="pj-num">{{ w.answers }} of {{ d.targetPerWard }}</td></tr> }</tbody>
          </table>
        </section>
      }
      @if (said.total() || said.search()) {
        <section class="ptx-block">
          <h3>In their own words</h3>
          <pj-filter-bar searchLabel="Search what people wrote" placeholder="A word" [(query)]="said.search" (search)="said.reload()" [filters]="[]" [showFilters]="false" />
          <ul class="grv-papers">@for (c of said.rows(); track $index) { <li>{{ c.text }} <span class="ptx-muted">Ward {{ c.wardNumber }}</span></li> } @empty { <li>Nothing matches</li> }</ul>
          <pj-pagination [loading]="said.loading()" [total]="said.total()" [skip]="said.skip()" [limit]="said.limit()" one="comment" many="comments" (skipChange)="said.setSkip($event)" (limitChange)="said.setLimit($event)" />
        </section>
      }
    } @else { <pj-skeleton width="60%" /><pj-skeleton width="90%" /> }`,
})
export class GrvSurveyResultsComponent {
  readonly surveyNo = input.required<string>();
  /** Changes when an answer was added while this was open. */
  readonly version = input(0);
  private grv = inject(GrvService);
  readonly plural = plural;
  readonly ward = signal('');
  readonly data = signal<GrvSurveyResults | null>(null);
  readonly failed = signal(false);
  private readonly path = computed(() => `/surveys/${encodeURIComponent(this.surveyNo())}`);
  readonly said = new PjRegister<GrvSurveyComment>((q) => this.grv.get<Page<GrvSurveyComment>>(`${this.path()}/comments`, { ...q, wardId: this.ward() }), {});

  constructor() {
    effect(() => {
      this.path();
      this.ward();
      this.version();
      queueMicrotask(() => this.load());
    });
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<GrvSurveyResults>(`${this.path()}/results`, { wardId: this.ward() }).subscribe({ next: (d) => this.data.set(d), error: () => this.failed.set(true) });
    this.said.reload();
  }

  optionText(options: { en: string }[], key: string | number): string {
    return typeof key === 'number' ? options[key]?.en : HAPPINESS.find((h) => h.level === key)?.en || key;
  }
}
