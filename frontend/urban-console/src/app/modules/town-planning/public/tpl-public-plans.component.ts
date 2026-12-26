import { Component, OnInit, computed, inject } from '@angular/core';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { dateText } from '../../../shared/format/pj-format';
import { PJ_UI, PjRegister, PjSummaryRow } from '../../../shared/ui';
import { UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { PLAN_TONE } from '../tpl-utils';

interface PublicPlan {
  planNo: string; name: string; nameTe: string | null; about: string | null; aboutTe: string | null; kind: string; state: string; stateText: string; stateTextTe: string; preparedBy: string | null; resolutionNo: string | null; resolutionOn: string | null;
  notificationNo: string | null; publishedOn: string | null; objectionsUntil: string | null; since: string | null; papers: { ref: string; title: string }[];
}

/** The city's master plan and every change to it, each with its orders and papers to open. */
@Component({
  selector: 'app-tpl-public-plans',
  standalone: true,
  imports: [...PJ_UI, UchPapersComponent],
  template: `
    <pj-filter-bar [searchLabel]="L('Search plans', 'ప్రణాళికలు వెతకండి')" [placeholder]="L('Name, resolution or notification number', 'పేరు, తీర్మానం లేదా నోటిఫికేషన్ సంఖ్య')" [(query)]="list.search" (search)="list.reload()" [showFilters]="false" />
    @if (list.failed()) { <pj-error-state [te]="te()" [heading]="L('We could not load the plans', 'ప్రణాళికలు తెరవలేకపోయాం')" (retry)="list.load()" /> }
    @else if (list.loading() && !list.rows().length) { <pj-skeleton shape="block" height="200px" /> }
    @else {
      @for (p of list.rows(); track p.planNo) {
        <article class="uch-card" [attr.aria-labelledby]="'pp-' + p.planNo">
          <div class="uch-block-head"><h2 [id]="'pp-' + p.planNo">{{ (te() && p.nameTe) || p.name }}</h2><pj-tag [tone]="tone[p.state]">{{ L(p.stateText, p.stateTextTe) }}</pj-tag></div>
          @if ((te() && p.aboutTe) || p.about; as about) { <p>{{ about }}</p> }
          <div class="pj-cols even"><pj-summary-list [rows]="facts(p)" />
            <div><h3>{{ L('Papers', 'పత్రాలు') }}</h3>@if (p.papers.length) { <app-uch-papers [papers]="p.papers" /> } @else { <p class="ptx-muted">{{ L('No papers are attached to this plan yet.', 'ఈ ప్రణాళికకు ఇంకా పత్రాలు జతచేయలేదు.') }}</p> }</div></div>
        </article>
      } @empty { <pj-empty-state icon="ri-map-2-line" [heading]="list.narrowed() ? L('No plan matches', 'ఏ ప్రణాళికా సరిపోలలేదు') : L('The city has not published a plan here yet', 'నగరం ఇంకా ఇక్కడ ప్రణాళిక ప్రచురించలేదు')" /> }
      <pj-pagination [loading]="list.loading()" [total]="list.total()" [skip]="list.skip()" [limit]="list.limit()" [one]="L('plan', 'ప్రణాళిక')" [many]="L('plans', 'ప్రణాళికలు')" (skipChange)="list.setSkip($event)" (limitChange)="list.setLimit($event)" />
    }
  `,
})
export class TplPublicPlansComponent implements OnInit {
  private api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly tone = PLAN_TONE;
  readonly list = new PjRegister<PublicPlan>((q) => this.api.get('/plans', q), {});

  ngOnInit(): void {
    this.list.load();
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  facts(p: PublicPlan): PjSummaryRow[] {
    const day = (v: string | null) => (v ? dateText(v, this.te() ? 'te' : 'en') : '');
    return [
      { label: this.L('In force since', 'అమలు తేదీ'), value: day(p.since) }, { label: this.L('Object until', 'అభ్యంతరాల గడువు'), value: p.state === 'OBJECTIONS' ? day(p.objectionsUntil) : '' }, { label: this.L('Prepared by', 'తయారు చేసినది'), value: p.preparedBy || '' },
      { label: this.L('Council resolution', 'కౌన్సిల్ తీర్మానం'), value: [p.resolutionNo, day(p.resolutionOn)].filter(Boolean).join(', ') }, { label: this.L('Government notification', 'ప్రభుత్వ నోటిఫికేషన్'), value: p.notificationNo || '' },
    ].filter((r) => r.value);
  }
}
