import { Component, OnInit, inject, input } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvArticle } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { GrvArticleViewComponent } from './grv-article-view.component';

/** The published guides, answers and lists of papers, to search and open in place: for citizens, and for the desk to read out. */
@Component({
  selector: 'app-grv-guides',
  standalone: true,
  imports: [...PJ_UI, GrvArticleViewComponent],
  template: `
    @let r = list;
    <pj-filter-bar [searchLabel]="L('Search the guides', 'మార్గదర్శకాలు వెతకండి')" [placeholder]="L('For example: trade licence', 'ఉదాహరణకు: వాణిజ్య లైసెన్సు')" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" />
    @if (r.failed()) { <pj-error-state [heading]="L('We could not load the guides', 'మార్గదర్శకాలు లోడ్ కాలేదు')" (retry)="r.load()" /> }
    @else {
      <ul class="grv-guides" [attr.aria-busy]="r.loading()">
        @for (a of r.rows(); track a.id) {
          <li><details><summary>{{ L(a.titleEn, a.titleTe || undefined) }}</summary><div><app-grv-article-view [article]="a" [reader]="reader()" /></div></details></li>
        } @empty {
          @if (!r.loading()) { <li><p class="ptx-muted">{{ L('Nothing matches. Try another word.', 'ఏదీ సరిపోలలేదు. మరో పదం ప్రయత్నించండి.') }}</p></li> }
        }
      </ul>
      @if (r.total() > r.limit() || r.skip()) {
        <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="L('guide', 'మార్గదర్శి')" [many]="L('guides', 'మార్గదర్శకాలు')" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
      }
    }`,
})
export class GrvGuidesComponent implements OnInit {
  readonly reader = input(false);
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly list = new PjRegister<GrvArticle>((q) => this.grv.get<Page<GrvArticle>>('/knowledge', q), {});

  ngOnInit(): void {
    this.list.load();
  }
}
