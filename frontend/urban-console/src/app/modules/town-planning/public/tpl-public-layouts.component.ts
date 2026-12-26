import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { TplShape } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { dateText } from '../../../shared/format/pj-format';
import { PJ_UI, PjPage, PjRegister, PjSummaryRow } from '../../../shared/ui';
import { TplMapComponent } from '../parts/tpl-map.component';
import { sqMetres } from '../tpl-utils';

export interface PublicLayout {
  caseNo: string; name: string; by: string | null; wardNumber: number | null; address: string | null; surveyNo: string | null; areaSqm: number | null; state: string; stateText: string; stateTextTe: string; documentNo: string | null; issuedOn: string | null;
  plots: number; held: string[]; openSpaceSqm: number; latitude: number | null; longitude: number | null;
}
type Page = PjPage<PublicLayout> & { counts: Record<string, number> };

/** What a buyer must know: which plots the city still holds. */
export function heldText(held: string[], te = false): string {
  if (!held.length) return te ? 'నగరం ఏ ప్లాటునూ హామీగా ఉంచుకోలేదు.' : 'The city holds no plot as security.';
  const all = held.length > 12 ? `${held.slice(0, 12).join(', ')} ${te ? 'ఇంకా' : 'and'} ${held.length - 12} ${te ? 'మరిన్ని' : 'more'}` : held.length > 1 && !te ? `${held.slice(0, -1).join(', ')} and ${held[held.length - 1]}` : held.join(', ');
  return te ? `ప్లాట్లు ${all}: పనులు పూర్తయ్యే వరకు నగరం హామీగా ఉంచింది. ఇప్పుడు కొనవద్దు.` : `${held.length === 1 ? 'Plot' : 'Plots'} ${all} ${held.length === 1 ? 'is' : 'are'} held as security until the works are done. Do not buy ${held.length === 1 ? 'it' : 'them'} yet.`;
}

/** Layouts the city approved, for anyone buying a plot: what is approved, how far the works are, and which plots may not be sold yet. */
@Component({
  selector: 'app-tpl-public-layouts',
  standalone: true,
  imports: [...PJ_UI, TplMapComponent],
  template: `
    <div class="tpl-tabs" role="group" [attr.aria-label]="L('Show', 'చూపించు')">
      @for (t of tabs; track t.key) { <button type="button" [attr.aria-pressed]="list.filters()['state'] === t.key" (click)="list.setFilter('state', t.key)">{{ L(t.en, t.te) }} <span>{{ counts()[t.key || 'all'] || 0 }}</span></button> }
    </div>
    <pj-filter-bar [searchLabel]="L('Search approved layouts', 'ఆమోదించిన లేఅవుట్లు వెతకండి')" [placeholder]="L('Name, survey number, developer or place', 'పేరు, సర్వే సంఖ్య, డెవలపర్ లేదా ప్రదేశం')" [(query)]="list.search" (search)="list.reload()" [showFilters]="false" />
    @if (list.failed()) { <pj-error-state [te]="te()" [heading]="L('We could not load the layouts', 'లేఅవుట్లు తెరవలేకపోయాం')" (retry)="list.load()" /> }
    @else if (list.loading() && !list.rows().length) { <pj-skeleton shape="block" height="420px" /> }
    @else if (list.rows().length) {
      <div class="tpl-wards">
        <div class="tpl-wards-map">@if (chosen(); as c) { <app-tpl-map [marked]="plots()" [centre]="c.longitude && c.latitude ? [c.longitude, c.latitude] : null" [te]="te()" [label]="c.name" height="100%" /> }</div>
        <div class="uch-side">
          <ul class="tpl-takings uch-card" [attr.aria-label]="L('Approved layouts', 'ఆమోదించిన లేఅవుట్లు')">
            @for (x of list.rows(); track x.caseNo) {
              <li [class.on]="chosen()?.caseNo === x.caseNo"><button type="button" class="tpl-taking" [attr.aria-expanded]="chosen()?.caseNo === x.caseNo" (click)="show(x)">
                <span><b>{{ x.name }}</b><small>{{ where(x) }}</small></span><pj-tag [tone]="x.state === 'DONE' ? 'done' : 'pending'">{{ L(x.stateText, x.stateTextTe) }}</pj-tag></button>
                @if (chosen()?.caseNo === x.caseNo) { <div class="tpl-taking-more"><p [class.tpl-late]="x.held.length">{{ held(x.held, te()) }}</p><pj-summary-list [rows]="facts(x)" />@if (noPlots()) { <p class="ptx-muted">{{ L('Its plots are not drawn on the map.', 'దీని ప్లాట్లు మ్యాప్‌లో లేవు.') }}</p> }</div> }
              </li>
            }
          </ul>
          <pj-pagination [loading]="list.loading()" [total]="list.total()" [skip]="list.skip()" [limit]="list.limit()" [one]="L('layout', 'లేఅవుట్')" [many]="L('layouts', 'లేఅవుట్లు')" (skipChange)="list.setSkip($event)" (limitChange)="list.setLimit($event)" />
        </div>
      </div>
    } @else { <pj-empty-state icon="ri-layout-grid-line" [heading]="L('No approved layout matches', 'ఆమోదించిన లేఅవుట్ ఏదీ సరిపోలలేదు')" [text]="L('A layout that is not in this list is not approved. Ask the planning office before you buy.', 'ఈ జాబితాలో లేని లేఅవుట్‌కు ఆమోదం లేదు. కొనే ముందు ప్రణాళికా కార్యాలయాన్ని అడగండి.')" /> }
  `,
})
export class TplPublicLayoutsComponent implements OnInit {
  private api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly held = heldText;
  readonly tabs = [{ key: '', en: 'All', te: 'అన్నీ' }, { key: 'DONE', en: 'Finally approved', te: 'తుది ఆమోదం' }, { key: 'WORKS', en: 'Works going on', te: 'పనులు జరుగుతున్నాయి' }, { key: 'FINAL', en: 'Works done', te: 'పనులు పూర్తి' }];
  readonly counts = signal<Record<string, number>>({});
  readonly chosen = signal<PublicLayout | null>(null);
  readonly plots = signal<TplShape[]>([]);
  readonly noPlots = signal(false);
  readonly list = new PjRegister<PublicLayout>(
    (q) => this.api.get<Page>('/layouts', q).pipe(tap((p) => { this.counts.set(p.counts); if (!p.items.some((x) => x.caseNo === this.chosen()?.caseNo)) { if (p.items[0]) this.show(p.items[0]); else this.chosen.set(null); } })), { state: '' });

  ngOnInit(): void {
    this.list.load();
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  show(x: PublicLayout): void {
    this.chosen.set(x);
    this.noPlots.set(false);
    this.api.get<TplShape[]>(`/layouts/${encodeURIComponent(x.caseNo)}/plots`).subscribe({ next: (p) => { if (this.chosen()?.caseNo === x.caseNo) { this.plots.set(p); this.noPlots.set(!p.length); } }, error: () => { if (this.chosen()?.caseNo === x.caseNo) { this.plots.set([]); this.noPlots.set(true); } } });
  }

  where(x: PublicLayout): string {
    return [x.wardNumber && `${this.L('Ward', 'వార్డు')} ${x.wardNumber}`, x.address].filter(Boolean).join(', ');
  }

  facts(x: PublicLayout): PjSummaryRow[] {
    const te = this.te();
    return [
      { label: this.L('Approval number', 'ఆమోదం సంఖ్య'), value: x.documentNo || '' }, { label: this.L('Approved on', 'ఆమోదం తేదీ'), value: x.issuedOn ? dateText(x.issuedOn, te ? 'te' : 'en') : '' }, { label: this.L('Developer', 'డెవలపర్'), value: x.by || '' },
      { label: this.L('Survey number', 'సర్వే సంఖ్య'), value: x.surveyNo || '' }, { label: this.L('Land', 'స్థలం'), value: sqMetres(x.areaSqm, te) }, { label: this.L('Plots', 'ప్లాట్లు'), value: `${x.plots}` }, { label: this.L('Parks and open space', 'పార్కులు, ఖాళీ స్థలం'), value: sqMetres(x.openSpaceSqm, te) },
    ].filter((r) => r.value);
  }
}
