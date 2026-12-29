import { Component, computed, inject, input, output } from '@angular/core';
import { FncService } from '../../../core/services/fnc.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { FncCase, FncNotice, caseTag, noticeTag } from '../fnc-safety';
import { closeCaseAsk, courtAsk, cutAsk, noticeAnswerAsk, noticeAsk, orderAsk, publishAsk, sealAsk } from '../fnc-steps';
import { FncSetup } from '../fnc-utils';
import { FncFilesComponent } from './fnc-files.component';

/** The one step this case waits for from this person, if any. */
export function caseStep(c: FncCase | null): { text: string; ask: () => Ask } | null {
  const k = c?.can;
  if (!c || !k) return null;
  if (k.answer) return { text: 'Answer the notice', ask: () => noticeAnswerAsk(c) };
  if (k.seal) return { text: 'Record the sealing', ask: () => sealAsk(c) };
  if (c.danger && k.order) return { text: 'Order it closed', ask: () => orderAsk(c) };
  if (k.notice) return { text: `Give the ${c.next.en.toLowerCase()}`, ask: () => noticeAsk(c) };
  return k.order && c.next.code === 'ORDER' ? { text: 'Order it closed', ask: () => orderAsk(c) } : null;
}

/** Action on an unsafe building, step by step in the order the law sets: what was given and answered, what comes now, and what is still shut. */
@Component({
  selector: 'app-fnc-case',
  standalone: true,
  imports: [...PJ_UI, FncFilesComponent, IconComponent],
  template: `
    @let c = item();
    <div class="fnc-line"><h2>{{ c.groundEn }}</h2><pj-tag [tone]="tag(c).tone">{{ tag(c).text }}</pj-tag></div>
    <p class="fnc-small">Case {{ c.caseNo }}, opened {{ date(c.openedAt) }}{{ staff() ? ' by ' + c.openedBy : '' }}@if (c.danger) {. <b class="fnc-late">People in danger</b> }</p>
    <p>{{ c.text }}</p>
    <ol class="fnc-ladder">
      @for (n of c.notices; track n.noticeNo) {
        <li [class.now]="!n.over && open()"><div class="fnc-line"><h3>{{ n.en }}</h3><pj-tag [tone]="mark(n).tone">{{ mark(n).text }}</pj-tag></div>
          <p>{{ n.text }}</p><p class="fnc-small">{{ n.servedEn }} on {{ date(n.servedOn) }}. Notice {{ n.noticeNo }}</p>
          @if (n.answer) { <p class="fnc-said"><b>The owner, {{ date(n.answeredAt) }}:</b> {{ n.answer }}</p><app-fnc-files [refs]="n.answerPapers" what="Paper" /> }
          <app-fnc-files [refs]="[n.photo]" what="The notice as served" />
          <button type="button" class="pj-link" (click)="paper.emit(n)"><app-icon name="ri-printer-line" [size]="16"></app-icon> See the notice</button></li>
      }
      @for (a of ahead(); track a.en) { <li class="ahead" [class.next]="a.next"><h3>{{ a.en }}</h3><p class="fnc-small">@if (!a.ready) { <app-icon name="ri-lock-line" [size]="14"></app-icon>&ngsp;}{{ a.text }}</p></li> }
      @if (c.orderNo) { <li [class.now]="c.state === 'ORDERED'"><h3>Order to close and seal</h3><p>{{ c.orderText }}</p><p class="fnc-small">Order {{ c.orderNo }} by {{ c.orderedBy }}, {{ date(c.orderedAt) }}</p></li> }
      @if (c.sealedAt) { <li [class.now]="c.state === 'SEALED'"><h3>Sealed</h3><p class="fnc-small">{{ date(c.sealedAt) }} by {{ c.sealedBy }}</p><app-fnc-files [refs]="[c.sealPhoto]" what="The seal" /></li> }
      @if (c.closedAt) { <li><h3>Closed</h3><p>{{ c.closedText }}</p><p class="fnc-small">{{ date(c.closedAt) }} by {{ c.closedBy }}</p></li> }
    </ol>
    @if (c.cuts.length || c.court || c.publicFrom) {
      <ul class="fnc-plain">
        @for (k of c.cuts; track k.code) { <li><b>{{ k.en }}</b><span>{{ k.restoredOn ? 'Given back on ' + date(k.restoredOn) : k.doneOn ? 'Cut on ' + date(k.doneOn) : 'Asked for on ' + date(k.sentOn) }}. Letter {{ k.letterNo }}</span></li> }
        @if (c.court; as k) { <li><b>Court case {{ k.caseNo }}</b><span>{{ k.court }}, filed {{ date(k.filedOn) }}@if (k.nextOn) {. Next hearing {{ date(k.nextOn) }}}@if (k.outcome) {. {{ k.outcome }}}</span></li> }
        @if (c.publicFrom) { <li><b>On the public list</b><span>Since {{ date(c.publicFrom) }}</span></li> }
      </ul>
    }
    @if (c.needsChief) { <p class="fnc-small">The notices have run out. The Commissioner can now order it closed.</p> }
    @if (steps().length) { <div class="pj-btn-row">@for (s of steps(); track s.text) { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask.emit(s.ask())">{{ s.text }}</button> }</div> }
  `,
})
export class FncCaseComponent {
  readonly item = input.required<FncCase>();
  readonly setup = input<FncSetup | null>(null);
  readonly staff = input(true);
  readonly ask = output<Ask>();
  readonly paper = output<FncNotice>();
  readonly fnc = inject(FncService);
  readonly date = dateText;
  readonly tag = caseTag;
  readonly mark = noticeTag;
  readonly open = computed(() => this.item().state === 'NOTICE');

  /** The steps not taken yet: the notices still to give, then the order. */
  readonly ahead = computed(() => {
    const c = this.item();
    if (c.state !== 'NOTICE') return [];
    const left = (this.setup()?.enforce?.notices || []).slice(c.notices.length).map((n) => ({ en: n.en, days: n.days }));
    return [...left, { en: 'Order to close and seal', days: 0 }].map((s, i) => ({
      en: s.en, next: !i, ready: (!i && !c.next.locked) || (c.danger && !s.days), text: c.danger && !s.days ? 'Can be given at once by the Commissioner, because people are in danger' : i ? 'After the one before it has run out' : c.next.locked ? `Opens on ${dateText(c.next.opensOn!)}, when the notice before it has run out` : s.days ? `Can be given now, with ${s.days} days to act` : 'Can be given now, by the Commissioner',
    }));
  });

  /** The step the case waits for is on top of the page (caseStep); here are the others. */
  readonly steps = computed(() => {
    const c = this.item(), k = c.can, out: { text: string; ask: () => Ask }[] = [];
    if (k.notice && k.order) out.push({ text: `Give the ${c.next.en.toLowerCase()}`, ask: () => noticeAsk(c) });
    if (k.cut) out.push({ text: 'Power or water cut', ask: () => cutAsk(c, this.setup()) });
    if (k.court) out.push({ text: 'Court case', ask: () => courtAsk(c) });
    if (k.publish) out.push({ text: c.publicFrom ? 'Take off the public list' : 'Show to the public', ask: () => publishAsk(c) });
    if (k.close) out.push({ text: 'Close the case', ask: () => closeCaseAsk(c) });
    return out;
  });
}
