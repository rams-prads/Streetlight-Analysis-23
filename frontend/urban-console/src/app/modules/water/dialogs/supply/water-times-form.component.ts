import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SupplyTimes } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WEEKDAYS } from '../../call-utils';
import { todayIso } from '../../water-utils';
import { WaterAreaPickComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Publish the days and hours water comes to one or more areas; people there can be told by SMS (SRS WTR-FR-025). */
@Component({
  selector: 'app-water-times-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaPickComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Publish supply times" saveText="Publish" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Where" hint="A zone’s times hold for all its DMAs that have none of their own" [error]="err('sup-areas')"><app-water-area-pick fieldId="sup-areas" [(value)]="f.areaIds" /></pj-field>
      @for (row of f.rows; track row; let i = $index) {
        <fieldset class="pj-choices wtr-times-row" [id]="'sup-row-' + i" tabindex="-1">
          <legend>{{ f.rows.length === 1 ? 'Days and hours' : 'Time ' + (i + 1) }}</legend>
          <div class="wtr-choices">@for (d of days; track d.value) { <label class="pj-choice"><input type="checkbox" [checked]="row.weekdays.includes(d.value)" (change)="flip(row.weekdays, d.value)" /><span>{{ d.en }}</span></label> }</div>
          <div class="wtr-inline-row">
            <pj-field label="From"><input class="pj-input short" type="time" [name]="'s' + i" [(ngModel)]="row.starts" /></pj-field>
            <pj-field label="To"><input class="pj-input short" type="time" [name]="'e' + i" [(ngModel)]="row.ends" /></pj-field>
            @if (f.rows.length > 1) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="f.rows.splice(i, 1)">Remove</button> }
          </div>
          @if (err('sup-row-' + i)) { <p class="wtr-error" role="alert">{{ err('sup-row-' + i) }}</p> }
        </fieldset>
      }
      @if (f.rows.length < 14) { <button type="button" class="pj-btn pj-btn-secondary wtr-fit" (click)="f.rows.push(blank())">Add another time</button> }
      <div class="wtr-form-grid">
        <pj-field label="Starting" [error]="err('sup-from')"><input id="sup-from" class="pj-input" type="date" name="from" [min]="today" [(ngModel)]="f.fromDate" /></pj-field>
        <pj-field label="Note for people" hint="For example: store water for two days" [optional]="true"><input class="pj-input" name="note" maxlength="300" [(ngModel)]="f.note" autocomplete="off" /></pj-field>
      </div>
      <label class="pj-choice"><input type="checkbox" name="tell" [(ngModel)]="f.tellPeople" /><span>Tell everyone with a connection there by SMS</span></label>
    </app-water-dialog>
  `,
})
export class WaterTimesFormComponent extends WaterForm<{ message: string; areas: number; told: number }> implements OnInit {
  /** The area whose times are being changed; its present times are filled in. */
  readonly start = input<SupplyTimes | null>(null);
  readonly days = WEEKDAYS;
  readonly today = todayIso();
  f: any = { areaIds: [], rows: [this.blank()], fromDate: this.today, note: '', tellPeople: true };

  ngOnInit(): void {
    const s = this.start();
    if (!s) return;
    this.f.areaIds = [s.area.id];
    if (s.rows.length) this.f.rows = s.rows.map((r) => ({ weekdays: [...r.weekdays], starts: r.from, ends: r.to }));
    this.f.note = s.note || '';
  }

  blank() {
    return { weekdays: [0, 1, 2, 3, 4, 5, 6], starts: '06:00', ends: '07:00' };
  }

  flip(list: number[], v: number): void {
    const i = list.indexOf(v);
    if (i < 0) list.push(v);
    else list.splice(i, 1);
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[!f.areaIds.length, 'sup-areas', 'Choose at least one zone or DMA'],
      ...f.rows.map((r: any, i: number) => [!r.weekdays.length || !r.starts || !r.ends || r.starts === r.ends, `sup-row-${i}`, !r.weekdays.length ? 'Choose the days' : 'Give a start and a different end'] as [boolean, string, string]),
      [!f.fromDate || f.fromDate < this.today, 'sup-from', 'Choose today or a later day']])) return;
    this.send(this.water.post('/supply/times', { ...f, note: f.note.trim() || null }), 'sup-areas');
  }
}
