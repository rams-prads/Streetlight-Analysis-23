import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvArticle, GrvUnanswered } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText } from '../grv-utils';
import { ARTICLE_KINDS, articleKind } from '../knowledge-utils';
import { GrvArticleEditComponent } from '../parts/grv-article-edit.component';
import { GrvArticleViewComponent } from '../parts/grv-article-view.component';

/** The content team's desk (SRS GRV-FR-026): the articles, and the questions the assistant could not answer. */
@Component({
  selector: 'app-grv-knowledge',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, GrvArticleEditComponent, GrvArticleViewComponent],
  templateUrl: './grv-knowledge.component.html',
})
export class GrvKnowledgeComponent implements OnInit {
  @Input() access!: GrvAccess;
  /** "questions" or "review": straight to what the home page counted. */
  @Input() part = '';
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly kinds = ARTICLE_KINDS;
  readonly kindText = articleKind;
  readonly views = [{ value: 'review_due', label: 'Due to be looked over' }, { value: 'hidden', label: 'Not published' }, { value: 'untranslated', label: 'No Telugu yet' }];
  readonly tab = signal<'articles' | 'questions'>('articles');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly editing = signal(false);
  /** Writing a new one; with the question it answers when it started from one. */
  readonly writing = signal<{ question: GrvUnanswered | null } | null>(null);

  readonly articles = new PtxRegister<GrvArticle>((q) => this.grv.get<Page<GrvArticle>>('/knowledge', q), { kind: '', view: '' }, {
    kind: articleKind, view: (v) => this.views.find((x) => x.value === v)?.label || v,
  });
  readonly questions = new PtxRegister<GrvUnanswered>((q) => this.grv.get<Page<GrvUnanswered>>('/chat/questions', q), { view: '' }, { view: (v) => (v === 'dealt' ? 'Dealt with' : 'All') });

  ngOnInit(): void {
    if (this.part === 'questions') this.show('questions');
    else if (this.part === 'review') this.articles.setFilter('view', 'review_due');
    else this.articles.load();
  }

  show(tab: 'articles' | 'questions'): void {
    this.tab.set(tab);
    (tab === 'articles' ? this.articles : this.questions).load();
  }

  open(a: GrvArticle): void {
    this.editing.set(false);
    this.articles.open(a);
  }

  tag(a: GrvArticle): { tone: 'problem' | 'neutral' | 'pending' | 'done'; text: string } {
    if (a.reviewDue) return { tone: 'problem', text: 'Look it over' };
    if (!a.published) return { tone: 'neutral', text: 'Not published' };
    return a.translated ? { tone: 'done', text: 'Published' } : { tone: 'pending', text: 'No Telugu yet' };
  }

  saved(a: GrvArticle): void {
    this.notice.set({ tone: 'ok', text: `“${a.titleEn}” saved${a.published ? '; citizens can read it now' : '. It is not published yet'}.` });
    this.editing.set(false);
    this.writing.set(null);
    this.articles.closePanel();
    (this.tab() === 'articles' ? this.articles : this.questions).load();
  }

  dealt(q: GrvUnanswered): void {
    this.grv.post(`/chat/questions/${q.id}/dealt`).subscribe({
      next: () => this.questions.load(),
      error: (e) => this.notice.set({ tone: 'error', text: grvErrorText(e) }),
    });
  }
}
