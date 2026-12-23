import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { BulkMeterMonth } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { todayIso, yesterdayIso } from '../../water-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** One day's water through every bulk meter (SRS WTR-FR-022). A day entered twice is corrected, not added. */
@Component({
  selector: 'app-water-inflow-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Enter bulk meter readings" saveText="Save the readings" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Day" hint="Water that passed in these 24 hours" [error]="err('inf-day')"><input id="inf-day" class="pj-input" type="date" name="day" [max]="today" [ngModel]="day" (ngModelChange)="day = $event; fill()" /></pj-field>
      <div class="wtr-form-grid">
        @for (m of meters(); track m.assetNo) {
          <pj-field [label]="m.name + ' (kL)'" [hint]="hint(m)" [optional]="true" [error]="err('inf-' + m.assetNo)"><input class="pj-input short" [id]="'inf-' + m.assetNo" type="number" min="0" step="0.001" [name]="m.assetNo" [(ngModel)]="kl[m.assetNo]" /></pj-field>
        }
      </div>
    </app-water-dialog>
  `,
})
export class WaterInflowFormComponent extends WaterForm<{ message: string; saved: number; corrected: number }> implements OnInit {
  readonly meters = input.required<BulkMeterMonth[]>();
  /** The first day to enter. */
  readonly startDay = input('');
  readonly today = todayIso();
  day = '';
  kl: Record<string, number | null> = {};

  ngOnInit(): void {
    this.day = this.startDay() || yesterdayIso();
    this.fill();
  }

  /** What was entered for the day already, so it can be put right. */
  fill(): void {
    this.kl = Object.fromEntries(this.meters().map((m) => [m.assetNo, this.had(m) ? Number(this.had(m)!.kl) : null]));
  }

  private had(m: BulkMeterMonth) {
    return m.days.find((d) => d.day === this.day);
  }

  hint(m: BulkMeterMonth): string {
    const had = this.had(m);
    return `${m.intoArea ? `Into ${m.intoArea.name}` : ''}${had ? `, entered ${had.source === 'SCADA' ? 'by SCADA' : `by ${had.by}`}` : ''}`;
  }

  save(): void {
    const rows = Object.entries(this.kl).filter(([, v]) => v != null && String(v) !== '');
    if (!this.fine([[!this.day || this.day > this.today, 'inf-day', 'Choose today or an earlier day'], [!rows.length, 'inf-day', 'Enter at least one reading'],
      ...rows.map(([no, v]) => [Number(v) < 0 || Number(v) > 10_000_000, `inf-${no}`, 'Enter 0 or more kilolitres'] as [boolean, string, string])])) return;
    this.send(this.water.post('/losses/inflows', { source: 'METER', rows: rows.map(([assetNo, v]) => ({ assetNo, day: this.day, kl: String(v) })) }), 'inf-day');
  }
}
