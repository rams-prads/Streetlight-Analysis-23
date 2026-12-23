import { Component, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterShutdown } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { hoursText, localInput } from '../../call-utils';
import { WaterAreaPickComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Plan a shutdown: everyone with a connection there is told at once (SRS WTR-FR-025). */
@Component({
  selector: 'app-water-shutdown-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaPickComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Plan a shutdown" saveText="Plan it and tell everyone" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Where there will be no water" hint="Everyone with a connection there gets an SMS" [error]="err('shut-areas')"><app-water-area-pick fieldId="shut-areas" [(value)]="areaIds" /></pj-field>
      <div class="wtr-form-grid">
        <pj-field label="From" [error]="err('shut-from')"><input id="shut-from" class="pj-input" type="datetime-local" name="from" [ngModel]="from()" (ngModelChange)="from.set($event)" /></pj-field>
        <pj-field label="To" [error]="err('shut-to')"><input id="shut-to" class="pj-input" type="datetime-local" name="to" [ngModel]="to()" (ngModelChange)="to.set($event)" /></pj-field>
      </div>
      <pj-field label="Why, as people will read it" hint="For example: a new valve on the main at Subedari" [error]="err('shut-why')"><textarea id="shut-why" class="pj-input" rows="2" maxlength="300" name="why" [(ngModel)]="reason"></textarea></pj-field>
      @if (short()) { <pj-field [label]="'Why with less than ' + hoursText(noticeHours()) + ' of notice'" hint="Kept with the record; people do not see it" [error]="err('shut-short')"><textarea id="shut-short" class="pj-input" rows="2" maxlength="300" name="short" [(ngModel)]="shortWhy"></textarea></pj-field> }
    </app-water-dialog>
  `,
})
export class WaterShutdownFormComponent extends WaterForm<WaterShutdown> {
  readonly noticeHours = input(24);
  readonly hoursText = hoursText;
  readonly from = signal(localInput(48));
  readonly to = signal(localInput(54));
  readonly short = computed(() => !!this.from() && new Date(this.from()).getTime() < Date.now() + this.noticeHours() * 3600_000);
  areaIds: string[] = [];
  reason = '';
  shortWhy = '';

  save(): void {
    const from = new Date(this.from());
    const to = new Date(this.to());
    if (!this.fine([[!this.areaIds.length, 'shut-areas', 'Choose at least one zone or DMA'], [!this.from() || from <= new Date(), 'shut-from', 'Give a time still to come'], [!this.to() || to <= from, 'shut-to', 'The end must be after the start'],
      [this.reason.trim().length < 5, 'shut-why', 'Say why (5 letters or more)'], [this.short() && this.shortWhy.trim().length < 5, 'shut-short', 'Say why it cannot wait (5 letters or more)']])) return;
    this.send(this.water.post('/supply/shutdowns', { areaIds: this.areaIds, startsAt: from.toISOString(), endsAt: to.toISOString(), reason: this.reason.trim(), shortNotice: this.short() ? this.shortWhy.trim() : null }), 'shut-areas');
  }
}
