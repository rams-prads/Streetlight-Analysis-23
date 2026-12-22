import { Component, input } from '@angular/core';
import { GrvPillar } from '../../../core/models/grv.model';
import { changeText, valueText } from '../insight-utils';

/** The six groups of good governance indicators (SRS GRV-FR-029), on the dashboard and in the committee's report. */
@Component({
  selector: 'app-grv-pillars',
  standalone: true,
  template: `
    <div class="grv-pillars">
      @for (p of pillars(); track p.key) {
        <section class="ptx-home-panel"><h2>{{ p.label }}</h2>
          <dl>@for (i of p.indicators; track i.key) {
            <div [class.off]="i.state !== 'OK'"><dt>{{ i.label }}@if (i.of && i.state === 'OK') { <span class="ptx-cell-note">{{ i.of }}</span> }</dt>
              <dd>{{ valueText(i) }}@if (changeText(i); as c) { <span class="grv-move" [class]="c.tone">{{ c.text }}</span> }</dd></div>
          }</dl></section>
      }
    </div>`,
})
export class GrvPillarsComponent {
  readonly pillars = input.required<GrvPillar[]>();
  readonly valueText = valueText;
  readonly changeText = changeText;
}
