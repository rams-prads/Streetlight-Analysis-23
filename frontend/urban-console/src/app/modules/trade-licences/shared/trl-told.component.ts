import { Component, input } from '@angular/core';
import { TrlPublication } from '../../../core/models/trl.model';
import { TagComponent } from '../../../shared/ui';

/** What each department was told of a licence, and what it did with it. */
@Component({
  selector: 'app-trl-told',
  standalone: true,
  imports: [TagComponent],
  template: `
    <ul class="trl-told">
      @for (r of of().results; track r.module) {
        <li><div><b>{{ r.moduleName }}</b><span class="trl-sub">{{ r.text }}</span></div>
          <pj-tag [tone]="r.state === 'DONE' ? 'done' : r.state === 'WAIT' ? 'pending' : 'neutral'">{{ r.state === 'DONE' ? 'Told' : r.state === 'WAIT' ? 'To do' : 'Not needed' }}</pj-tag></li>
      }
    </ul>
  `,
})
export class TrlToldComponent {
  readonly of = input.required<TrlPublication>();
}
