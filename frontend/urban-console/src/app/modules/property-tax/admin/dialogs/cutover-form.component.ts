import { Component, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CutoverCheck } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { todayIso } from '../../ptx-utils';

interface Row {
  wardNumber: number;
  assessments: number;
  annualDemand: string;
  arrears: string;
  collection: string;
}

/** Reads "ward, assessments, yearly demand, arrears, collection" rows, as pasted from a sheet or a CSV file. A heading row is skipped. */
export function readCutover(text: string): { rows: Row[]; bad: number[] } {
  const rows: Row[] = [];
  const bad: number[] = [];
  text.split(/\r?\n/).forEach((line, i) => {
    if (!line.trim()) return;
    // a sheet pastes with tabs; commas inside its numbers (12,34,567) are only separators there
    const cells = (line.includes('\t') ? line.split('\t').map((c) => c.replaceAll(',', '')) : line.split(',')).map((c) => c.trim().replace(/^"|"$/g, '').replace(/^₹\s*/, ''));
    const ok = cells.length >= 4 && cells.slice(0, 5).every((c) => /^-?\d+(\.\d+)?$/.test(c)) && /^\d+$/.test(cells[0]) && /^\d+$/.test(cells[1]);
    if (ok) rows.push({ wardNumber: Number(cells[0]), assessments: Number(cells[1]), annualDemand: cells[2], arrears: cells[3], collection: cells[4] || '0' });
    else if (rows.length || bad.length || i > 0) bad.push(i + 1);
  });
  return { rows, bad };
}

/** The old system's totals by ward, to be set beside what was loaded here. */
@Component({
  selector: 'app-cutover-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    <app-ptx-dialog heading="Compare with the old system" saveText="Compare" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <div class="ptx-form-grid">
        <pj-field label="Old system" hint="Its name, and the report the totals come from" [error]="err('cu-from')"><input id="cu-from" class="pj-input" name="from" maxlength="120" [(ngModel)]="source" autocomplete="off" /></pj-field>
        <pj-field label="Totals as on" [error]="err('cu-on')"><input id="cu-on" class="pj-input" type="date" name="on" [(ngModel)]="asOf" /></pj-field>
      </div>
      <pj-field label="Totals by ward" hint="One ward on each line: ward number, assessments, yearly demand, arrears, collection. Copy the cells from a sheet, or choose a CSV file." [error]="err('cu-rows')">
        <textarea id="cu-rows" class="pj-input ptx-mono-area" rows="8" name="rows" [ngModel]="text()" (ngModelChange)="text.set($event)" spellcheck="false"></textarea></pj-field>
      <pj-field label="CSV file" [optional]="true"><input class="pj-input" type="file" accept=".csv,text/csv" (change)="pick($event)" /></pj-field>
      @if (read().rows.length) { <p class="ptx-muted" role="status">{{ read().rows.length }} wards read.@if (read().bad.length) { Lines {{ read().bad.join(', ') }} could not be read. }</p> }
    </app-ptx-dialog>
  `,
})
export class CutoverFormComponent extends PtxForm<CutoverCheck> {
  source = '';
  asOf = todayIso();
  readonly text = signal('');
  readonly read = computed(() => readCutover(this.text()));

  async pick(e: Event): Promise<void> {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (file) this.text.set(await file.text());
  }

  save(): void {
    const { rows, bad } = this.read();
    if (!this.fine([[this.source.trim().length < 3, 'cu-from', 'Name the old system'], [!this.asOf || this.asOf > todayIso(), 'cu-on', 'Choose a date that is not in the future'],
      [!rows.length || !!bad.length, 'cu-rows', bad.length ? `Correct line ${bad.join(', ')}: five numbers, separated by commas or tabs` : 'Enter the totals of at least one ward']])) return;
    this.send(this.ptx.post<CutoverCheck>('/migration/cutover-checks', { source: this.source.trim(), asOf: this.asOf, rows }), 'cu-rows');
  }
}
