import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { GrvAccess, GrvAnswer } from '../../../core/models/grv.model';
import { Page } from '../../../core/models/ptx.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { channelText, dayText, happinessText } from '../grv-utils';
import { TOUCH_ONE } from '../insight-utils';
import { GrvTicketDrawerComponent } from './grv-ticket-drawer.component';

export interface AnswersAsked { heading: string; filters: { [key: string]: string }; }

/** The answers behind a number on the happiness or governance screen, down to the complaint, in a side panel. */
@Component({
  selector: 'app-grv-answers',
  standalone: true,
  imports: [...PJ_UI, GrvTicketDrawerComponent],
  template: `
    @let r = list;
    <pj-side-panel [open]="!!asked()" [heading]="asked()?.heading || ''" (closed)="closed.emit()">
      @if (asked()) {
        <div class="grv-form">
          <pj-field label="Search the answers"><input class="pj-input" type="search" placeholder="Number or words" [value]="r.search()" (change)="r.search.set($any($event.target).value); r.reload()" /></pj-field>
          <pj-field label="Show"><select class="pj-input" (change)="r.setFilter('level', $any($event.target).value)">
            @for (l of levels; track l.code) { <option [value]="l.code" [selected]="r.filters()['level'] === l.code">{{ l.text }}</option> }</select></pj-field>
        </div>
        @if (r.failed()) { <pj-error-state heading="We could not load the answers" (retry)="r.load()" /> }
        @else {
          <ul class="grv-answers" [attr.aria-busy]="r.loading()">
            @for (x of r.rows(); track $index) {
              <li><p><pj-tag [tone]="x.level === 'HAPPY' ? 'done' : x.level === 'UNHAPPY' ? 'problem' : 'neutral'">{{ happinessText(x.level) }}</pj-tag> {{ x.about }}</p>
                @if (x.comment) { <p>“{{ x.comment }}”</p> }
                <p class="ptx-cell-note">@if (x.touch === 'COMPLAINT') { <button type="button" class="pj-link" (click)="ticket.set(x.reference!)">{{ x.reference }}</button> } 
                  {{ line(x) }}</p></li>
            }
          </ul>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-emotion-line" heading="No answers here" text="No one has answered in this month, or your search finds nothing." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="answer" many="answers" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        }
      }
    </pj-side-panel>
    @if (ticket()) { <app-grv-ticket-drawer [ticketNo]="ticket()" [access]="access()" (closed)="ticket.set('')" (changed)="r.load()" /> }`,
})
export class GrvAnswersComponent {
  readonly access = input.required<GrvAccess>();
  readonly month = input.required<string>();
  readonly asked = input<AnswersAsked | null>(null);
  readonly closed = output<void>();
  private grv = inject(GrvService);
  readonly happinessText = happinessText;
  readonly ticket = signal('');
  readonly levels = [{ code: '', text: 'Every answer' }, { code: 'UNHAPPY', text: 'Unhappy' }, { code: 'NEUTRAL', text: 'Neither' }, { code: 'HAPPY', text: 'Happy' }];
  private fixed = computed(() => { const { level, ...rest } = this.asked()?.filters ?? {}; return { ...rest, month: this.month() }; });
  readonly list = new PtxRegister<GrvAnswer>((q) => this.grv.get<Page<GrvAnswer>>('/happiness/answers', { ...q, ...this.fixed() }), { level: '' }, { level: (v) => v });

  constructor() {
    effect(() => {
      const a = this.asked();
      untracked(() => { if (a) { this.list.search.set(''); this.list.setFilter('level', a.filters['level'] || ''); } });
    });
  }

  line(x: GrvAnswer): string {
    return [x.touch !== 'COMPLAINT' && [TOUCH_ONE[x.touch], x.reference].filter(Boolean).join(' '), dayText(x.at), x.wardNumber && `ward ${x.wardNumber}`, x.touch === 'COMPLAINT' && channelText(x.channel, 'en'), x.officerName && `fixed by ${x.officerName}`].filter(Boolean).join(', ');
  }
}
