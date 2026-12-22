import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvCommitteeReport, GrvLeagueRow } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { printArea } from '../../property-tax/ptx-utils';
import { dayText, grvErrorText } from '../grv-utils';
import { PARTS, driverName, driverText } from '../insight-utils';
import { GrvPillarsComponent } from './grv-pillars.component';

/** One month's good governance report, laid out for the Standing Committee: to print, and to mark as placed before it. */
@Component({
  selector: 'app-grv-committee-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent, GrvPillarsComponent],
  template: `
    <div class="rti-return-bar no-print">
      <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All reports</button>
      @if (r(); as r) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button>
        @if (r.mayPlace) { <button type="button" class="pj-btn pj-btn-main" (click)="placing.set(true)">Placed before the committee</button> }</div> }
    </div>
    @if (failed()) { <pj-error-state heading="We could not load the report" (retry)="load()" /> }
    @else if (r(); as r) {
      @let g = r.figures!;
      <article class="ptx-home-panel rti-return grv-committee ptx-print-area" aria-labelledby="grv-c-h">
        <header class="rti-return-head"><div><p class="rti-return-body">{{ ctx.cityName() }}</p><h2 id="grv-c-h">Good governance report, {{ r.label }}</h2>
          <p class="ptx-muted">For the Standing Committee. Figures as they were on {{ dayText(r.madeAt) }}.@if (r.placedOn) { Placed on {{ dayText(r.placedOn) }}{{ r.resolutionNo ? ', resolution ' + r.resolutionNo : '' }}. }</p></div></header>
        @if (r.remarks) { <p><b>Remarks:</b> {{ r.remarks }}</p> }
        <h3>Citizen Happiness Index</h3>
        @if (g.happiness.score !== null) {
          <p>{{ g.happiness.score }} out of 100, from {{ g.happiness.answers }} answers. @for (p of parts; track p.key) { {{ p.label }}: {{ g.happiness.parts[p.key] ?? 'nothing to go on' }}{{ $last ? '.' : ';' }} }</p>
        } @else { <p>No one answered in this month.</p> }
        @if (g.happiness.drivers.length) { <p>People were unhappy most about:</p><ul class="grv-papers">@for (d of g.happiness.drivers; track $index) { <li>{{ driverName(d) }}, {{ driverText(d) }}</li> }</ul> }
        <app-grv-pillars [pillars]="g.pillars" />
        @for (t of tables(r); track t.heading) {
          <h3>{{ t.heading }}</h3>
          @if (t.rows.length) {
            <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Name</th><th scope="col" class="pj-num">Score</th><th scope="col" class="pj-num">Received</th><th scope="col" class="pj-num">Fixed</th><th scope="col" class="pj-num">In time</th><th scope="col" class="pj-num">Late</th></tr></thead>
              <tbody>@for (x of t.rows; track x.key) { <tr><td>{{ x.name }}</td><td class="pj-num">{{ x.score?.toFixed(1) ?? 'Too few' }}</td><td class="pj-num">{{ x.received }}</td><td class="pj-num">{{ x.fixed }}</td><td class="pj-num">{{ x.inTime === null ? '–' : x.inTime.toFixed(1) + '%' }}</td><td class="pj-num">{{ x.late }}</td></tr> }</tbody></table></div>
          } @else { <p class="ptx-muted">None had enough complaints fixed to be ranked.</p> }
        }
        <h3>Hotspots</h3><p>{{ g.hotspots.found }} found, preventive work ordered at {{ g.hotspots.ordered }} and finished at {{ g.hotspots.done }}.</p>
      </article>
    } @else { <div class="ptx-home-panel" aria-hidden="true">@for (n of [1, 2, 3, 4]; track n) { <pj-skeleton width="80%" /> }</div> }
    <pj-side-panel [open]="placing()" heading="Placed before the committee" (closed)="placing.set(false)">
      <div class="grv-form">
        <pj-field label="Date of the meeting"><input class="pj-input short" type="date" name="on" [(ngModel)]="f.placedOn" /></pj-field>
        <pj-field label="Resolution number" [optional]="true"><input class="pj-input" maxlength="80" name="no" [(ngModel)]="f.resolutionNo" /></pj-field>
        <pj-field label="Remarks" [optional]="true" hint="Printed at the top of the report"><textarea class="pj-input" rows="4" maxlength="2000" name="remarks" [(ngModel)]="f.remarks"></textarea></pj-field>
        @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button></div>
      </div>
    </pj-side-panel>`,
})
export class GrvCommitteeReportComponent implements OnInit {
  readonly month = input.required<string>();
  readonly back = output<void>();
  readonly placed = output<GrvCommitteeReport>();
  private grv = inject(GrvService);
  readonly ctx = inject(FrameContextService);
  readonly dayText = dayText;
  readonly parts = PARTS;
  readonly driverText = driverText;
  readonly driverName = driverName;
  readonly r = signal<GrvCommitteeReport | null>(null);
  readonly failed = signal(false);
  readonly placing = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  f = { placedOn: '', resolutionNo: '', remarks: '' };

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<GrvCommitteeReport>(`/governance/reports/${this.month()}`).subscribe({ next: (r) => this.r.set(r), error: () => this.failed.set(true) });
  }

  tables(r: GrvCommitteeReport): { heading: string; rows: GrvLeagueRow[] }[] {
    const g = r.figures!;
    return [{ heading: 'Departments', rows: g.departments }, { heading: 'Best wards', rows: g.bestWards }, ...(g.worstWards.length ? [{ heading: 'Wards that need help', rows: g.worstWards }] : [])];
  }

  print(): void {
    printArea();
  }

  save(): void {
    this.error.set(this.f.placedOn ? '' : 'Choose the date of the meeting.');
    if (!this.f.placedOn) return;
    this.busy.set(true);
    this.grv.post<GrvCommitteeReport>(`/governance/reports/${this.month()}/placed`, this.f).subscribe({
      next: (r) => { this.busy.set(false); this.placing.set(false); this.r.set(r); this.placed.emit(r); },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
