import { Component, computed, input, output } from '@angular/core';
import { TplCase, TplGoods, TplNoticeRow } from '../../../core/models/tpl.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { UchPhotoComponent } from '../../user-charges/parts/uch-parts';

/** The notices of an enforcement case in the order the law sets: those given, with how each was served and answered, and those still ahead. Then what was taken away. */
@Component({
  selector: 'app-tpl-notices',
  standalone: true,
  imports: [...PJ_UI, IconComponent, UchPhotoComponent],
  template: `
    @if (x().notices?.length || x().noticesAhead?.length) {
      <section class="uch-card" aria-labelledby="tn-h"><h2 id="tn-h">{{ L('Notices', 'నోటీసులు') }}</h2>
        <ol class="tpl-ladder">
          @for (n of x().notices || []; track n.noticeNo) {
            <li [class]="look(n)"><div class="uch-block-head"><h3>{{ n.title }}</h3><pj-tag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag></div>
              <p>{{ n.text }}</p>
              <p class="ptx-muted">{{ L('Given', 'ఇచ్చిన తేదీ') }} {{ date(n.issuedOn, lang()) }}@if (n.servedOn) {. {{ L('Served', 'అందజేసినది') }} {{ date(n.servedOn, lang()) }}, {{ te() ? n.servedHowTe : n.servedHow?.toLowerCase() }}}</p>
              @if (n.answer) { <p class="tpl-said answer"><b>{{ L('Answer', 'జవాబు') }}@if (n.answeredAt) {, {{ date(n.answeredAt, lang()) }}}:</b> {{ n.answer }}</p> }
              @if (n.photo) { <div class="tpl-photos"><app-uch-photo [ref]="n.photo" [alt]="'Photo of ' + n.title + ' as served'" /></div> }
              <button type="button" class="pj-link" (click)="paper.emit(n.noticeNo)"><app-icon name="ri-printer-line" [size]="16"></app-icon> {{ L('See the notice', 'నోటీసు చూడండి') }}</button></li>
          }
          @for (a of x().noticesAhead || []; track a.code) {
            <li class="ahead"><h3>{{ (te() && a.titleTe) || a.title }}</h3><p class="ptx-muted"><app-icon name="ri-lock-line" [size]="14"></app-icon> {{ a.days ? L('Only when the one before it has run out. Then ' + a.days + ' days to act.', 'ముందు నోటీసు గడువు ముగిశాకే. తర్వాత ' + a.days + ' రోజుల గడువు.') : L('Only when the one before it has run out.', 'ముందు నోటీసు గడువు ముగిశాకే.') }}</p></li>
          }
        </ol></section>
    }
    @if (x().goods?.length) {
      <section class="uch-card" aria-labelledby="tn-g"><h2 id="tn-g">{{ L('Goods taken', 'స్వాధీనం చేసుకున్న వస్తువులు') }}</h2>
        <ul class="uch-lines">@for (g of x().goods; track g.goodsNo) { <li><div><b>{{ g.quantity }} x {{ g.item }}</b><small>{{ where(g) }}</small></div><pj-tag [tone]="g.state === 'KEPT' ? (g.over ? 'problem' : 'pending') : g.state === 'RETURNED' ? 'done' : 'neutral'">{{ goodsText(g) }}</pj-tag></li> }</ul></section>
    }
  `,
})
export class TplNoticesComponent {
  readonly x = input.required<TplCase>();
  readonly te = input(false);
  readonly paper = output<string>();
  readonly date = dateText;
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  look(n: TplNoticeRow): string {
    return !n.servedOn ? 'now' : n.over || !n.answerBy ? 'over' : 'now';
  }

  tag(n: TplNoticeRow): { tone: PjTone; text: string } {
    if (!n.servedOn) return { tone: 'pending', text: this.L('To be served', 'అందజేయాలి') };
    if (!n.answerBy) return { tone: 'neutral', text: this.L('Served', 'అందజేశారు') };
    return n.over ? { tone: 'neutral', text: this.L(`Ran out ${dateText(n.answerBy)}`, `గడువు ముగిసింది ${dateText(n.answerBy, 'te')}`) } : { tone: 'info', text: this.L(`Until ${dateText(n.answerBy)}`, `గడువు ${dateText(n.answerBy, 'te')}`) };
  }

  where(g: TplGoods): string {
    if (g.state !== 'KEPT') return `${dateText(g.doneOn!, this.lang())}. ${g.note || ''}`.trim();
    return this.L(`At ${g.keptAt}, until ${dateText(g.keepUntil)}`, `${g.keptAt} వద్ద, ${dateText(g.keepUntil, 'te')} వరకు`);
  }

  goodsText(g: TplGoods): string {
    return g.state === 'KEPT' ? (g.over ? this.L('Time is over', 'గడువు ముగిసింది') : this.L('In the store', 'నిల్వలో')) : g.state === 'RETURNED' ? this.L('Given back', 'తిరిగి ఇచ్చారు') : this.L('Disposed of', 'పారవేశారు');
  }
}
