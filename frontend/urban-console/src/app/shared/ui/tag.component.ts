import { Component, input } from '@angular/core';

/** The five status tones of spec 3.1. Every tag is a word as well as a colour. */
export type PjTone = 'done' | 'pending' | 'problem' | 'info' | 'neutral';

/**
 * Status tag (spec section 5): a pill with 12px bold text in a status colour, always a word ("Paid", "Due", "Late").
 *
 *   <pj-tag tone="problem">Late</pj-tag>
 */
@Component({
  selector: 'pj-tag',
  standalone: true,
  host: {
    class: 'pj-tag',
    '[class.done]': "tone() === 'done'",
    '[class.pending]': "tone() === 'pending'",
    '[class.problem]': "tone() === 'problem'",
    '[class.info]': "tone() === 'info'",
  },
  template: `<ng-content></ng-content>`,
})
export class TagComponent {
  readonly tone = input<PjTone>('neutral');
}
