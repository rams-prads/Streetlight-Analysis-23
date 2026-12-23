import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { CitizenServiceAnswer, WaterHearing } from '../../../../core/models/water-service.model';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { Ask } from '../../../../shared/register';
import { TagComponent } from '../../../../shared/ui';
import { dateText, whenText } from '../../call-utils';
import { addDays } from '../../sections/service/service-registers';

/** The consumer's answer to a disconnection notice or to a case about the meter (SRS WTR-FR-013, 019). */
export function noticeAsk(kind: 'notice' | 'case', no: string, mobile: string, te = false): Ask {
  const L = (en: string, t: string) => (te ? t : en);
  return {
    te, heading: L('Your answer', 'మీ సమాధానం'), saveText: L('Send my answer', 'సమాధానం పంపండి'),
    path: kind === 'notice' ? `/citizen/notices/${encodeURIComponent(no)}/answer` : `/citizen/hearings/${encodeURIComponent(no)}/reply`,
    intro: L('Say why you do not agree, or what you ask for. An officer reads it before anything is decided.', 'మీరు ఎందుకు అంగీకరించడం లేదో, లేదా ఏమి కోరుతున్నారో చెప్పండి. నిర్ణయానికి ముందు అధికారి చదువుతారు.'),
    fields: [{ key: 'reply', label: L('Your answer', 'మీ సమాధానం'), kind: 'long', min: 10 },
      { key: 'documents', label: L('Papers or photos', 'పత్రాలు లేదా ఫోటోలు'), kind: 'files', optional: true, hint: L('A receipt, for example', 'ఉదాహరణకు రసీదు') }],
    body: (v) => ({ ...v, mobile: mobile || null }),
    done: () => (kind === 'notice' ? L('Your answer is sent. The supply stays on until it is decided.', 'మీ సమాధానం అందింది. నిర్ణయం వరకు సరఫరా కొనసాగుతుంది.') : L('Your answer is sent to the water office.', 'మీ సమాధానం నీటి కార్యాలయానికి అందింది.')),
  };
}

export function specialReadingAsk(consumerNo: string, mobile: string, fee: number, te = false): Ask {
  const L = (en: string, t: string) => (te ? t : en);
  return {
    te, heading: L('Ask for a meter reading', 'మీటర్ రీడింగ్ కోరండి'), saveText: L('Ask for it', 'కోరండి'), path: `/citizen/special-readings${mobile ? `?mobile=${encodeURIComponent(mobile)}` : ''}`,
    intro: L(`A reader comes on the day you choose, for example before you move house. ${moneyExact(fee)} is added to your account.`, `మీరు కోరిన రోజున సిబ్బంది వస్తారు. ${moneyExact(fee)} మీ ఖాతాకు చేర్చబడుతుంది.`),
    fields: [{ key: 'wantedOn', label: L('Day', 'రోజు'), kind: 'date', min: addDays(0), max: addDays(60), value: addDays(2) }, { key: 'reason', label: L('Why you need it', 'ఎందుకు కావాలి'), kind: 'long', min: 5 }],
    body: (v) => ({ ...v, consumerNo }), done: () => L('Your request is made. A reader will come on that day.', 'మీ అభ్యర్థన అందింది. ఆ రోజున సిబ్బంది వస్తారు.'),
  };
}

interface Combined { upin: string; address: string; propertyTax: number; water: { consumerNo: string; due: number }[]; total: number }

/** What a consumer must know about beyond the bill: a notice to answer, a case, an offer to settle, the sewer, one bill for water and tax. */
@Component({
  selector: 'app-water-citizen-notices',
  standalone: true,
  imports: [TagComponent],
  host: { style: 'display: contents' },
  template: `
    @let s = service();
    @if (s.notice; as n) {
      @if (!n.answered) {
        <section class="pj-citizen-card">
          <h2 class="pj-heading">{{ L('Your supply may be cut', 'మీ నీటి సరఫరా నిలిపివేయవచ్చు') }}</h2>
          <p>{{ L('Pay ' + money(n.dues) + ' by ' + dateText(n.until) + ', or answer the notice before then.', dateText(n.until) + ' లోపు ' + money(n.dues) + ' చెల్లించండి, లేదా నోటీసుకు సమాధానం ఇవ్వండి.') }} <span class="pj-mono">{{ n.orderNo }}</span></p>
          <div class="pj-btn-row">
            <button type="button" class="pj-btn pj-btn-main" (click)="pay.emit()">{{ L('Pay now', 'ఇప్పుడే చెల్లించండి') }}</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="answer.emit({ kind: 'notice', no: n.orderNo })">{{ L('Answer the notice', 'నోటీసుకు సమాధానం') }}</button>
          </div>
        </section>
      }
    }
    @for (h of s.cases; track h.caseNo) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ h.purpose === 'TAMPER' ? L('Notice about your meter', 'మీ మీటర్ గురించి నోటీసు') : L('Your answer to the disconnection notice', 'నిలిపివేత నోటీసుకు మీ సమాధానం') }}</h2>
        <p><pj-tag [tone]="h.state === 'DECIDED' ? 'done' : h.canReply ? 'problem' : 'pending'">{{ h.outcomeText || h.stateText }}</pj-tag> <span class="pj-mono case-no">{{ h.caseNo }}</span></p>
        @if (h.purpose === 'TAMPER') { <p>{{ h.grounds }}</p> }
        @if (h.state === 'HEARING' && h.hearingAt) { <p>{{ L('You will be heard on', 'విచారణ తేదీ:') }} <b>{{ whenText(h.hearingAt) }}</b>, {{ h.hearingPlace }}.</p> }
        @if (h.orderText) { <p>{{ h.orderText }}</p> }
        @if (charge(h); as amount) { <p>{{ L('To pay:', 'చెల్లించాల్సింది:') }} <b>{{ money(amount) }}</b></p> }
        @if (h.canReply) {
          @if (h.replyBy) { <p class="pj-muted">{{ L('Answer by ' + dateText(h.replyBy) + '. Nothing is charged before you are heard.', dateText(h.replyBy) + ' లోపు సమాధానం ఇవ్వండి. మీ మాట వినే వరకు ఏ ఛార్జీ ఉండదు.') }}</p> }
          <button type="button" class="pj-btn pj-btn-main wtr-fit" (click)="answer.emit({ kind: 'case', no: h.caseNo })">{{ L('Send my answer', 'సమాధానం పంపండి') }}</button>
        }
      </section>
    }
    @if (s.offer; as o) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ L('Settle for ' + money(o.pay), money(o.pay) + 'తో పూర్తిగా తీర్చండి') }}</h2>
        <p>{{ L('You owe ' + money(o.due) + '. Pay ' + money(o.pay) + ' in full by ' + dateText(o.until) + ' and ' + money(o.waive) + ' of the late penalty is waived.', 'మీ బాకీ ' + money(o.due) + '. ' + dateText(o.until) + ' లోపు ' + money(o.pay) + ' పూర్తిగా చెల్లిస్తే ' + money(o.waive) + ' ఆలస్య రుసుము మాఫీ.') }}</p>
        <button type="button" class="pj-btn pj-btn-main wtr-fit" (click)="pay.emit()">{{ L('Pay and settle', 'చెల్లించి తీర్చండి') }}</button>
      </section>
    }
    @if (s.temporary?.state === 'ACTIVE') { <p class="pj-citizen-note">{{ L('This is a temporary connection. It ends on ' + dateText(s.temporary!.validTo) + '; ask the water office before then for more time.', 'ఇది తాత్కాలిక కనెక్షన్. ' + dateText(s.temporary!.validTo) + 'న ముగుస్తుంది; ఎక్కువ సమయం కావాలంటే ముందే కార్యాలయాన్ని అడగండి.') }}</p> }
    @if (s.sewer?.late) { <p class="pj-citizen-note">{{ L('Your house had to join the sewer by ' + dateText(s.sewer!.connectBy) + '. Apply from the services below.', dateText(s.sewer!.connectBy) + ' లోపు మీ ఇల్లు మురుగు కాలువకు కలపాల్సింది. కింద సేవల నుండి దరఖాస్తు చేయండి.') }}</p> }
    @if (s.specialReading.wantedOn; as d) { <p class="pj-citizen-note">{{ L('A reader comes on ' + dateText(d) + ' for the reading you asked for.', 'మీరు కోరిన రీడింగ్ కోసం ' + dateText(d) + 'న సిబ్బంది వస్తారు.') }}</p> }
    @if (combined(); as b) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ L('Everything on this property', 'ఈ ఆస్తిపై మొత్తం') }}</h2>
        <dl class="wtr-kv">
          <div><dt>{{ L('Property tax', 'ఆస్తి పన్ను') }}</dt><dd>{{ money(b.propertyTax) }}</dd></div>
          @for (w of b.water; track w.consumerNo) { <div><dt>{{ L('Water', 'నీరు') }} {{ w.consumerNo }}</dt><dd>{{ money(w.due) }}</dd></div> }
          <div><dt>{{ L('Together', 'కలిపి') }}</dt><dd><b>{{ money(b.total) }}</b></dd></div>
        </dl>
        <p class="pj-muted">{{ L('Each is still paid on its own page.', 'ఒక్కొక్కటి దాని పేజీలోనే చెల్లించాలి.') }}</p>
      </section>
    }
  `,
  styles: `.case-no { margin-left: var(--pj-space-2); }`,
})
export class WaterCitizenNoticesComponent {
  readonly service = input.required<CitizenServiceAnswer>();
  readonly consumerNo = input.required<string>();
  readonly mobile = input<string>('');
  readonly answer = output<{ kind: 'notice' | 'case'; no: string }>();
  readonly pay = output<void>();
  private water = inject(WaterService);
  private i18n = inject(WaterI18nService);
  readonly combined = signal<Combined | null>(null);
  readonly money = moneyExact;
  readonly dateText = dateText;
  readonly whenText = whenText;

  constructor() {
    effect(() => {
      const [on, consumerNo, mobile] = [this.service().combinedBill, this.consumerNo(), this.mobile()];
      untracked(() => this.combined.set(null));
      // left out without a word when the property is not under this sign-in
      if (on) this.water.get<{ bill: Combined | null }>('/combined-bill', { consumerNo, mobile }).subscribe({ next: (r) => this.combined.set(r.bill), error: () => undefined });
    });
  }

  charge(h: WaterHearing): number {
    return h.state === 'DECIDED' ? (h.finalPenalty || 0) + (h.finalCharge || 0) : 0;
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }
}
