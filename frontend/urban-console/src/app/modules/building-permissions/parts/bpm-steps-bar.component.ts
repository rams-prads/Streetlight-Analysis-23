import { Component, computed, input, output, signal } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmStepButton } from '../bpm-utils';

/** The buttons of an application: what matters now is a button, the rest wait behind "Other steps" so the page stays calm. */
@Component({
  selector: 'app-bpm-steps-bar',
  standalone: true,
  imports: [IconComponent],
  template: `
    @for (b of now(); track b.text) { <button type="button" class="pj-btn fnc-big" [class.pj-btn-main]="b.main" [class.pj-btn-secondary]="!b.main" [disabled]="busy()" (click)="pick.emit(b)"><app-icon [name]="b.icon" [size]="20"></app-icon> {{ b.text }}</button> }
    @if (rest().length) {
      <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-expanded]="more()" (click)="more.set(!more())"><app-icon [name]="more() ? 'ri-arrow-up-s-line' : 'ri-arrow-down-s-line'" [size]="20"></app-icon> {{ more() ? 'Fewer steps' : 'Other steps (' + rest().length + ')' }}</button>
      @if (more()) { <ul class="bpm-more-steps">@for (b of rest(); track b.text) { <li><button type="button" [disabled]="busy()" (click)="pick.emit(b)"><app-icon [name]="b.icon" [size]="20"></app-icon><span>{{ b.text }}</span></button></li> }</ul> }
    }
  `,
  styles: `:host { display: contents; }`,
})
export class BpmStepsBarComponent {
  readonly steps = input.required<BpmStepButton[]>();
  readonly busy = input(false);
  readonly pick = output<BpmStepButton>();
  readonly more = signal(false);
  /** How many spare steps fit beside the main ones: more than that are folded away. */
  readonly keep = input(2);
  private readonly spare = computed(() => this.steps().filter((b) => !b.main));
  readonly now = computed(() => (this.spare().length > this.keep() ? this.steps().filter((b) => b.main) : this.steps()));
  readonly rest = computed(() => (this.spare().length > this.keep() ? this.spare() : []));
}
