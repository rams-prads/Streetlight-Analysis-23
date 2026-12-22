import { Component, ElementRef, inject, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { GrvChatAnswer, GrvThing } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { ItemListComponent } from '../../../shared/citizen/citizen-ui.components';
import { grvErrorText } from '../grv-utils';
import { keepDraft } from '../report-draft';
import { thingItem, thingPage } from '../status-utils';
import { GrvArticleViewComponent } from './grv-article-view.component';

interface Turn {
  asked: string;
  said?: GrvChatAnswer;
  error?: string;
}

/**
 * The assistant (SRS GRV-FR-026): a question in English or Telugu, answered from the person's own live records, the guides, or by
 * taking them to the complaint form with their words already in it. It says so when it has no answer.
 */
@Component({
  selector: 'app-grv-chat',
  standalone: true,
  imports: [FormsModule, ItemListComponent, GrvArticleViewComponent],
  template: `
    <div class="grv-chat">
      <ul class="grv-chat-log" #log role="log" [attr.aria-label]="L('Questions and answers', 'ప్రశ్నలు, సమాధానాలు')" tabindex="0">
        @for (t of turns(); track $index) {
          <li class="grv-chat-me">{{ t.asked }}</li>
          <li class="grv-chat-it">
            @if (t.error) { <p class="grv-error">{{ t.error }}</p> }
            @else if (t.said; as a) {
              @if (a.article; as x) {
                <p><b>{{ L(x.titleEn, x.titleTe || undefined) }}</b></p>
                <app-grv-article-view [article]="x" [rateHere]="false" (helpful)="rate(a, $event)" />
              } @else {
                <p>{{ a.text }}</p>
                @if (a.things?.length) { <pj-item-list [items]="items(a.things!)" (open)="open(a.things!, $event.id)" /> }
                @if (a.more) { <button type="button" class="pj-link" (click)="navigate.emit('citizen/status')">{{ L('See all of them', 'అన్నీ చూడండి') }}</button> }
                @if (a.kind === 'REPORT') { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="report(t.asked, a.categoryCode || '')">{{ L('Report it', 'తెలియజేయండి') }}</button></div> }
                @if (a.askPerson) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="report(t.asked, 'ASK_INFO')">{{ L('Send it to a person', 'అధికారికి పంపండి') }}</button></div> }
                @if (a.lookUp) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('citizen/status')">{{ L('Look it up', 'వెతకండి') }}</button></div> }
              }
            } @else { <p class="ptx-muted">{{ L('Looking…', 'వెతుకుతోంది…') }}</p> }
          </li>
        } @empty {
          <li class="grv-chat-it">
            <p>{{ L('Ask about your dues, your applications, or how to get something done. English or Telugu.', 'మీ బకాయిలు, దరఖాస్తులు లేదా ఏదైనా పని ఎలా చేయాలో అడగండి. తెలుగు లేదా ఇంగ్లీష్.') }}</p>
            <div class="pj-btn-row">@for (q of starters; track q[0]) { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask(L(q[0], q[1]))">{{ L(q[0], q[1]) }}</button> }</div>
          </li>
        }
      </ul>
      <form class="grv-chat-ask" (submit)="$event.preventDefault(); ask(text)">
        <label class="pj-sr-only" for="grv-chat-text">{{ L('Your question', 'మీ ప్రశ్న') }}</label>
        <input id="grv-chat-text" class="pj-input" name="text" maxlength="500" autocomplete="off" [placeholder]="L('Type your question', 'మీ ప్రశ్న టైప్ చేయండి')" [(ngModel)]="text" />
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">{{ L('Ask', 'అడగండి') }}</button>
      </form>
    </div>`,
})
export class GrvChatComponent {
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  private router = inject(Router);
  private log = viewChild<ElementRef<HTMLElement>>('log');
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly turns = signal<Turn[]>([]);
  readonly busy = signal(false);
  readonly starters: [string, string][] = [
    ['How much do I owe?', 'నేను ఎంత చెల్లించాల్సి ఉంది?'],
    ['What is the status of my applications?', 'నా దరఖాస్తుల స్థితి ఏమిటి?'],
    ['What papers do I need to change the owner of a property?', 'ఆస్తి పేరు మార్పుకు ఏ పత్రాలు కావాలి?'],
  ];
  text = '';

  items(xs: GrvThing[]) {
    return xs.map((x) => thingItem(x, this.L));
  }

  ask(question: string): void {
    const asked = question.trim();
    if (asked.length < 2 || this.busy()) return;
    this.text = '';
    this.busy.set(true);
    this.turns.update((t) => [...t, { asked }]);
    this.toEnd();
    const answer = (x: Partial<Turn>) => {
      this.turns.update((t) => [...t.slice(0, -1), { asked, ...x }]);
      this.busy.set(false);
      this.toEnd();
    };
    this.grv.post<GrvChatAnswer>('/chat', { text: asked, language: this.i18n.lang() }).subscribe({ next: (said) => answer({ said }), error: (e) => answer({ error: grvErrorText(e) }) });
  }

  /** The newest question at the top of what is showing, so its answer is read from the start. */
  private toEnd(): void {
    setTimeout(() => {
      const box = this.log()?.nativeElement;
      const mine = box?.querySelectorAll<HTMLElement>('.grv-chat-me');
      if (box && mine?.length) box.scrollTop = mine[mine.length - 1].offsetTop - box.offsetTop;
    });
  }

  rate(a: GrvChatAnswer, helpful: boolean): void {
    this.grv.post(`/chat/${a.id}/helpful`, { helpful }).subscribe({ error: () => undefined });
  }

  open(xs: GrvThing[], number: string): void {
    const x = xs.find((t) => t.number === number)!;
    if (x.moduleCode === 'GRV' && x.kind === 'COMPLAINT') this.navigate.emit('citizen/mine');
    else this.router.navigateByUrl(thingPage(x));
  }

  report(asked: string, categoryCode: string): void {
    keepDraft({ description: asked, categoryCode });
    this.navigate.emit('citizen/report');
  }
}
