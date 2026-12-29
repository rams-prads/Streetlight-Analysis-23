import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { TrlPlaceInfo, TrlPublication } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { placeAsk } from '../trl-steps';
import { errorText } from '../trl-utils';
import { TrlToldComponent } from './trl-told.component';

/** On a trade's record: the floor or the roof it uses, and what the other departments were last told of its licence. The officer sets the place, or tells them again. */
@Component({
  selector: 'app-trl-place-in',
  standalone: true,
  imports: [AskDialogComponent, TrlToldComponent],
  template: `
    <section class="trl-card" aria-labelledby="trl-told-h">
      <h2 id="trl-told-h" class="trl-h">Other departments</h2>
      @if (p(); as x) {
        <p class="trl-note">In its building: <b>{{ where() }}</b>.
          @if (x.canChange) { &ngsp;<button type="button" class="pj-link" (click)="asking.set(ask(licenceNo(), x))">Change<span class="pj-sr-only"> where it is</span></button> }</p>
        @if (x.last; as l) {
          <app-trl-told [of]="l" />
          <p class="trl-note">{{ l.whyText }}, told on {{ date(l.at) }}.</p>
          @if (l.waiting && x.canChange) { <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="again()">Tell them again</button></p> }
        } @else {
          <p class="trl-muted">Property Tax, Water, Fire NOC and User Charges are told when this licence is next issued, renewed or changed.</p>
          @if (x.canChange) { <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="again()">Tell them now</button></p> }
        }
      } @else if (!problem()) { <p class="trl-muted">Loading…</p> }
      @if (said()) { <p class="trl-done" role="status">{{ said() }}</p> }
      @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
    </section>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="trl.forms" (closed)="answered($event)" /> }
  `,
})
export class TrlPlaceInComponent {
  readonly licenceNo = input.required<string>();
  readonly trl = inject(TrlService);
  readonly p = signal<TrlPlaceInfo | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly busy = signal(false);
  readonly said = signal('');
  readonly problem = signal('');
  readonly date = dateText;
  readonly ask = placeAsk;
  readonly where = computed(() => {
    const s = this.p()?.spot;
    return s ? [s.kindName, s.where].filter(Boolean).join(', ').replace(/, ([A-Z])/, (_, c) => `, ${c.toLowerCase()}`) || 'the whole building' : 'the floor is not recorded';
  });

  constructor() {
    effect(() => {
      const no = this.licenceNo();
      untracked(() => this.load(no));
    });
  }

  private load(no: string): void {
    this.trl.get<TrlPlaceInfo>(`/establishments/${encodeURIComponent(no)}/place`).subscribe({ next: (p) => this.p.set(p), error: (e) => this.problem.set(errorText(e)) });
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.said.set(r.text);
    this.load(this.licenceNo());
  }

  again(): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ publication: TrlPublication; message: string }>(`/establishments/${encodeURIComponent(this.licenceNo())}/publish`).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.said.set(r.message);
        this.p.update((p) => (p ? { ...p, last: r.publication } : p));
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
