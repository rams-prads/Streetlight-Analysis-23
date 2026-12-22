import { Component, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { GrvArticle } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { modulePage } from '../status-utils';

/** One article as people read it: the answer, the papers to bring, the way to the service, and whether it helped. */
@Component({
  selector: 'app-grv-article-view',
  standalone: true,
  template: `
    @let a = article();
    <p class="grv-article-text">{{ L(a.bodyEn, a.bodyTe || undefined) }}</p>
    @if (a.documents.length) {
      <ul class="grv-papers">@for (d of a.documents; track d.en) { <li>{{ L(d.en, d.te || undefined) }}</li> }</ul>
    }
    @if (reader() && page()) {
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="router.navigateByUrl(page())">{{ L('Go to this service', 'ఈ సేవకు వెళ్లండి') }}</button></div>
    }
    @if (reader()) {
      <div class="grv-chat-helpful" aria-live="polite">
        @if (rated()) { <span>{{ L('Thank you. This helps us write better answers.', 'ధన్యవాదాలు. మంచి సమాధానాలు రాయడానికి ఇది సహాయపడుతుంది.') }}</span> }
        @else {
          <span>{{ L('Did this answer it?', 'ఇది సరిపోయిందా?') }}</span>
          <button type="button" class="pj-link" (click)="rate(true)">{{ L('Yes', 'అవును') }}</button>
          <button type="button" class="pj-link" (click)="rate(false)">{{ L('No', 'కాదు') }}</button>
        }
      </div>
    }`,
})
export class GrvArticleViewComponent {
  readonly article = input.required<GrvArticle>();
  /** A citizen reading for themselves, rather than staff reading it out. */
  readonly reader = input(true);
  /** Set where the answer itself is rated, not the article alone (the assistant). */
  readonly rateHere = input(true);
  readonly helpful = output<boolean>();
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  readonly router = inject(Router);
  readonly rated = signal(false);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);

  page(): string {
    const code = this.article().moduleCode;
    return code && code !== 'GRV' ? modulePage(code) : '';
  }

  rate(yes: boolean): void {
    this.rated.set(true);
    this.helpful.emit(yes);
    if (this.rateHere()) this.grv.post(`/knowledge/${this.article().id}/helpful`, { helpful: yes }).subscribe({ error: () => this.rated.set(false) });
  }
}
