import { Component, input } from '@angular/core';
import { CitizenSupply } from '../../../core/models/water-network.model';
import { TagComponent } from '../../../shared/ui';
import { whenText } from '../call-utils';
import { rowText } from '../network-utils';

/** When the water comes, when it will be off, and what the last test of it said (SRS WTR-FR-024, 025). */
@Component({
  selector: 'app-water-citizen-supply',
  standalone: true,
  imports: [TagComponent],
  template: `
    @let s = supply();
    @if (compact()) {
      @if (s.shutdowns[0]; as d) { <p class="pj-citizen-note" role="status">@if (lang() === 'te') { {{ whenText(d.startsAt) }} నుండి {{ whenText(d.endsAt) }} వరకు <b>నీరు రాదు</b>. } @else { <b>No water</b> from {{ whenText(d.startsAt) }} to {{ whenText(d.endsAt) }}. } {{ d.reason }}</p> }
      @else if (s.next; as n) { <p class="pj-citizen-note">{{ n.now ? L('Water is being supplied now, until', 'ఇప్పుడు నీరు వస్తోంది:') : L('Water comes next', 'తర్వాత నీరు వచ్చే సమయం:') }} <b>{{ whenText(n.now ? n.endsAt : n.startsAt) }}</b>{{ n.now ? L('', ' వరకు') : '' }}.</p> }
    } @else {
      <div class="pj-cols even">
        <section class="pj-citizen-card">
          <h2 class="pj-heading">{{ L('When water comes', 'నీరు వచ్చే సమయాలు') }}</h2>
          @if (s.rows.length) {
            @if (s.next; as n) { <p>{{ n.now ? L('It is on now, until', 'ఇప్పుడు వస్తోంది:') : L('Next:', 'తర్వాత:') }} <b>{{ whenText(n.now ? n.endsAt : n.startsAt) }}</b>{{ n.now ? L('', ' వరకు') : '' }}</p> }
            <ul class="wtr-lines">@for (r of s.rows; track $index) { <li><span>{{ rowText(r, lang()) }}</span></li> }</ul>
            @if (s.note) { <p class="pj-muted">{{ s.note }}</p> }
          } @else { <p class="pj-muted">{{ L('The times for your area are not published yet.', 'మీ ప్రాంత సమయాలు ఇంకా ప్రచురించలేదు.') }}</p> }
        </section>
        <section class="pj-citizen-card">
          <h2 class="pj-heading">{{ L('Planned shutdowns', 'ముందే తెలిపిన నిలిపివేతలు') }}</h2>
          @if (s.shutdowns.length) { <ul class="wtr-lines">@for (d of s.shutdowns; track d.shutdownNo) { <li><span><b>{{ whenText(d.startsAt) }} {{ L('to', '-') }} {{ whenText(d.endsAt) }}</b><span class="ptx-cell-note">{{ d.reason }}</span></span></li> }</ul> }
          @else { <p class="pj-muted">{{ L('None. You get an SMS before any.', 'ఏవీ లేవు. ముందుగా SMS వస్తుంది.') }}</p> }
          <h2 class="pj-heading">{{ L('Is the water safe?', 'నీరు సురక్షితమా?') }}</h2>
          @if (s.lastTest; as t) { <p><pj-tag [tone]="t.passed ? 'done' : 'problem'">{{ t.passed ? L('Safe', 'సురక్షితం') : L('Do not drink it', 'తాగవద్దు') }}</pj-tag> {{ L('Tested in your area on', 'మీ ప్రాంతంలో పరీక్ష తేదీ:') }} {{ whenText(t.takenAt) }}</p> }
          @else { <p class="pj-muted">{{ L('No test result for your area yet.', 'మీ ప్రాంతానికి ఇంకా పరీక్ష ఫలితం లేదు.') }}</p> }
        </section>
      </div>
    }
  `,
})
export class WaterCitizenSupplyComponent {
  readonly supply = input.required<CitizenSupply>();
  readonly lang = input<'en' | 'te'>('en');
  /** One line for the home page. */
  readonly compact = input(false);
  readonly whenText = whenText;
  readonly rowText = rowText;
  L = (en: string, te: string) => (this.lang() === 'te' ? te : en);
}
