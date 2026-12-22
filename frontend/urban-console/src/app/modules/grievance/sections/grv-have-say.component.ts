import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvAsk, GrvSuggestion, GrvSurvey, GrvTicket } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { dayText, grvErrorText } from '../grv-utils';
import { serviceName } from '../insight-utils';
import { OUTCOMES } from '../survey-utils';
import { GrvRateComponent } from '../parts/grv-rate.component';
import { GrvSurveyFormComponent } from '../parts/grv-survey-form.component';

/** Have your say (SRS GRV-FR-027): the surveys open now, a suggestion to the city, and what the city said to earlier ones. */
@Component({
  selector: 'app-grv-have-say',
  standalone: true,
  imports: [...PJ_UI, FormsModule, GrvSurveyFormComponent, GrvRateComponent],
  template: `
    <div class="pj-citizen">
      <div>
        <h1 class="pj-citizen-title">{{ L('Have your say', 'మీ అభిప్రాయం') }}</h1>
        <p class="pj-citizen-lead">{{ L('Tell the city how your ward is doing, or suggest something. Every suggestion gets an answer.', 'మీ వార్డు ఎలా ఉందో చెప్పండి, లేదా సూచన ఇవ్వండి. ప్రతి సూచనకు సమాధానం వస్తుంది.') }}</p>
      </div>
      <div class="pj-cols even">
        <div class="pj-citizen-col">
        <section class="pj-citizen-section">
          <h2>{{ L('Surveys open now', 'ప్రస్తుత సర్వేలు') }}</h2>
          @if (failed()) { <pj-error-state [heading]="L('We could not load the surveys', 'సర్వేలు లోడ్ కాలేదు')" (retry)="load()" /> }
          @for (s of surveys(); track s.surveyNo) {
            <div class="ptx-card">
              <h3 class="grv-card-title">{{ L(s.titleEn, s.titleTe || undefined) }}</h3>
              @if (s.answered) { <p role="status">{{ L('Thank you. You have answered this one.', 'ధన్యవాదాలు. మీరు దీనికి సమాధానం ఇచ్చారు.') }}</p> }
              @else if (answering() === s.surveyNo) { <app-grv-survey-form [survey]="s" [access]="access" (sent)="answered(s)" (cancelled)="answering.set('')" /> }
              @else {
                <p class="ptx-muted">{{ L(s.questions.length + (s.questions.length === 1 ? ' question' : ' questions') + '. Open until ' + dayText(s.closesOn) + '.', s.questions.length + ' ప్రశ్నలు. ' + dayText(s.closesOn) + ' వరకు.') }}</p>
                <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="answering.set(s.surveyNo)">{{ L('Answer it', 'సమాధానం ఇవ్వండి') }}</button></div>
              }
            </div>
          } @empty { @if (!failed()) { <p class="pj-citizen-note">{{ L('No survey is open now.', 'ప్రస్తుతం సర్వే ఏదీ లేదు.') }}</p> } }
        </section>
          @if (asks().length) {
            <section class="pj-citizen-section">
              <h2>{{ L('How did it go?', 'ఎలా జరిగింది?') }}</h2>
              @for (a of asks(); track a.kind + a.reference) {
                <div class="ptx-card"><h3 class="grv-card-title">{{ serviceName(a.moduleCode, a.moduleName) }}: {{ a.kind === 'PAYMENT' ? L('your payment', 'మీ చెల్లింపు') : a.title }}</h3>
                  <p class="ptx-cell-note">{{ a.reference }}, {{ dayText(a.at) }}</p>
                  <app-grv-rate [kind]="a.kind" [reference]="a.reference" [known]="true" /></div>
              }
            </section>
          }
        </div>
        <div class="pj-citizen-col">
          @if (kind()) {
            <section class="pj-citizen-section">
              <h2>{{ L('Suggest something', 'సూచన ఇవ్వండి') }}</h2>
              @if (sent(); as t) {
                <div class="ptx-alert ok" role="status">{{ L('Thank you. Your suggestion is ' + t.ticketNo + '. We will tell you by SMS what the city decides.', 'ధన్యవాదాలు. మీ సూచన సంఖ్య ' + t.ticketNo + '. నగరం నిర్ణయం SMS ద్వారా తెలియజేస్తాం.') }}</div>
              }
              <form class="grv-form" (submit)="$event.preventDefault(); suggest()">
                <pj-field [label]="L('Your suggestion', 'మీ సూచన')"><textarea class="pj-input" name="text" rows="4" maxlength="2000" [(ngModel)]="text"></textarea></pj-field>
                <pj-field [label]="L('Ward it is about', 'ఏ వార్డు గురించి')">
                  <select class="pj-input" name="ward" [(ngModel)]="ward"><option value="">{{ L('Choose', 'ఎంచుకోండి') }}</option>@for (w of access.wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }</select>
                </pj-field>
                @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
                <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Send it', 'పంపండి') }}</button></div>
              </form>
            </section>
          }
          @if (mine().length) {
            <section class="pj-citizen-section">
              <h2>{{ L('What you suggested', 'మీరు ఇచ్చిన సూచనలు') }}</h2>
              <ul class="grv-guides">
                @for (t of mine(); track t.id) {
                  <li><details><summary><span>{{ short(t.description) }}</span><pj-tag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag></summary>
                    <div><p class="grv-article-text">{{ t.description }}</p><p class="ptx-cell-note">{{ t.ticketNo }}, {{ dayText(t.createdAt) }}</p>
                      @if (t.reply) { <p class="grv-article-text"><b>{{ L('The city says:', 'నగరం సమాధానం:') }}</b> {{ t.reply.text }}</p> }</div></details></li>
                }
              </ul>
            </section>
          }
        </div>
      </div>
    </div>`,
})
export class GrvHaveSayComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly dayText = dayText;
  readonly serviceName = serviceName;
  readonly surveys = signal<GrvSurvey[]>([]);
  readonly mine = signal<GrvSuggestion[]>([]);
  /** The latest payments and finished applications not yet said anything about. */
  readonly asks = signal<GrvAsk[]>([]);
  readonly failed = signal(false);
  readonly answering = signal('');
  readonly sent = signal<GrvTicket | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  /** The kind of complaint that is a suggestion, as the grievance cell has set it up. */
  readonly kind = computed(() => this.access.departments.flatMap((d) => d.categories).find((c) => c.isActive && c.requestType === 'SUGGESTION'));
  text = '';
  ward = '';

  ngOnInit(): void {
    this.load();
    this.grv.get<Page<GrvAsk>>('/feedback/asks', { limit: 3 }).subscribe({ next: (p) => this.asks.set(p.items), error: () => undefined });
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<Page<GrvSurvey>>('/surveys', { limit: 20 }).subscribe({ next: (p) => this.surveys.set(p.items), error: () => this.failed.set(true) });
    this.grv.get<Page<GrvSuggestion>>('/suggestions', { limit: 20 }).subscribe({ next: (p) => this.mine.set(p.items), error: () => undefined });
  }

  answered(s: GrvSurvey): void {
    this.answering.set('');
    this.surveys.update((all) => all.map((x) => (x.surveyNo === s.surveyNo ? { ...x, answered: true } : x)));
  }

  short(t: string): string {
    return t.length > 60 ? `${t.slice(0, 58).trimEnd()}…` : t;
  }

  tag(t: GrvSuggestion) {
    const o = OUTCOMES.find((x) => x.code === t.reply?.outcome);
    return o ? { tone: o.tone, text: this.L(o.en, o.te) } : { tone: 'pending' as const, text: this.L('Waiting for an answer', 'సమాధానం రావాలి') };
  }

  suggest(): void {
    this.error.set(this.text.trim().length < 10 ? this.L('Write your suggestion in a sentence.', 'మీ సూచనను ఒక వాక్యంలో రాయండి.') : !this.ward ? this.L('Choose the ward.', 'వార్డు ఎంచుకోండి.') : '');
    if (this.error()) return;
    this.busy.set(true);
    this.grv.post<GrvTicket>('/tickets', { categoryCode: this.kind()!.code, description: this.text.trim(), wardId: this.ward }).subscribe({
      next: (t) => { this.busy.set(false); this.text = ''; this.sent.set(t); this.load(); },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
