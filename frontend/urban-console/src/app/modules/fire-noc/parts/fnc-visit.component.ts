import { Component, computed, input } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { FncVisit, farText } from '../fnc-safety';
import { dateTimeText } from '../fnc-utils';
import { FncFilesComponent } from './fnc-files.component';

/** What an inspector recorded on site: what is missing first, then what is in place, the photos and how near they stood. */
@Component({
  selector: 'app-fnc-visit',
  standalone: true,
  imports: [...PJ_UI, FncFilesComponent, IconComponent],
  template: `
    @let v = visit();
    <p class="fnc-seen-by">{{ v.person || 'The inspector' }}, {{ when(v.at) }}@if (v.awayM != null) {. <span [class.fnc-late]="v.far">{{ v.far ? 'Recorded ' + far(v.awayM) + ' from the building' : 'At the building' }}</span> }</p>
    @if (missing().length) {
      <h3>Not in place</h3>
      <ul class="fnc-seen">@for (f of missing(); track f.code) { <li class="no"><app-icon name="ri-close-circle-line" [size]="20"></app-icon><div><b>{{ f.en }}</b>@if (f.reading != null) { <span>Measured {{ f.reading }} {{ f.unit }}</span> }@if (f.note) { <span>{{ f.note }}</span> }<app-fnc-files [refs]="[f.photo]" /></div></li> }</ul>
    }
    @if (fine().length) {
      <details [open]="!missing().length"><summary>{{ fine().length }} in place</summary>
        <ul class="fnc-seen">@for (f of fine(); track f.code) { <li><app-icon name="ri-checkbox-circle-line" [size]="20"></app-icon><div>{{ f.en }}@if (f.reading != null) { <span>Measured {{ f.reading }} {{ f.unit }}</span> }</div></li> }</ul></details>
    }
    @if (v.remark) { <p class="fnc-said"><b>Note:</b> {{ v.remark }}</p> }
    <app-fnc-files [refs]="v.photos" what="Photo of the building" />
    @if (v.decidedBy) { <p class="fnc-seen-by">{{ v.state === 'RETURNED' ? 'Sent back' : 'Accepted' }} by {{ v.decidedBy }}, {{ when(v.decidedAt) }}@if (v.decisionNote) {: {{ v.decisionNote }}}</p> }
  `,
})
export class FncVisitComponent {
  readonly visit = input.required<FncVisit>();
  readonly when = dateTimeText;
  readonly far = farText;
  readonly missing = computed(() => this.visit().found.filter((f) => f.ok === false));
  readonly fine = computed(() => this.visit().found.filter((f) => f.ok));
}
