import { Component, input, output } from '@angular/core';
import { FinCheck } from '../../../core/models/fin.model';
import { TagComponent } from '../../../shared/ui';

/** What stands before a close: what is done, what must be done first, and what is worth a look. */
@Component({
  selector: 'app-fin-checks',
  standalone: true,
  imports: [TagComponent],
  template: `
    <ul class="fin-checks">
      @for (c of checks(); track c.key) {
        <li>
          <div>
            <b>{{ c.label }}</b>
            @if (!c.ok) {
              <span class="fin-note">{{ c.detail }}</span>
              @if (c.section) { <button type="button" class="pj-link" (click)="go.emit(c.section)">Go there</button> }
            }
          </div>
          <pj-tag [tone]="c.ok ? 'done' : c.blocking ? 'problem' : 'pending'">{{ c.ok ? 'Done' : c.blocking ? 'Must be done' : 'Worth a look' }}</pj-tag>
        </li>
      }
    </ul>
  `,
})
export class FinChecksComponent {
  readonly checks = input.required<FinCheck[]>();
  readonly go = output<string>();
}
