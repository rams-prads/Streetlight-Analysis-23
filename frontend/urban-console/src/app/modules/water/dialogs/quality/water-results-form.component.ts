import { Component, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { QualityTest, WaterSample } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { compressPhoto, dataUrlToBlob, errorText } from '../../water-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** The laboratory's results, each beside its limit. A value outside it warns the area as soon as it is saved (SRS WTR-FR-024). */
@Component({
  selector: 'app-water-results-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="'Results of ' + sample().sampleNo" [saveText]="bad().length ? 'Save and warn the area' : 'Save the results'" [danger]="!!bad().length" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-muted">{{ sample().pointName }}. Results cannot be changed once saved.</p>
      <pj-field label="Laboratory" [error]="err('res-lab')"><input id="res-lab" class="pj-input" name="lab" maxlength="150" [(ngModel)]="lab" autocomplete="off" /></pj-field>
      <div class="wtr-form-grid">
        @for (t of tests(); track t.code) {
          <pj-field [label]="t.en + (t.unit && t.unit !== 'count' ? ' (' + t.unit + ')' : '')" [hint]="'Limit: ' + t.limitText" [optional]="!t.required" [error]="err('res-' + t.code) || (outside(t) ? 'Outside the limit' : '')">
            <input class="pj-input short" [id]="'res-' + t.code" type="number" step="any" min="0" [name]="t.code" [ngModel]="values()[t.code]" (ngModelChange)="set(t.code, $event)" />
          </pj-field>
        }
      </div>
      <pj-field label="Laboratory report" [optional]="true" [hint]="uploading() ? 'Adding the report…' : reportRef ? 'Report added' : 'PDF or photo'" [error]="err('res-report')"><input id="res-report" class="pj-input" type="file" accept="application/pdf,image/*" (change)="attach($event)" /></pj-field>
      @if (bad().length) { <p class="ptx-alert warn" role="status">{{ bad().join(', ') }} outside the limit. Saving opens an incident and tells everyone in the area not to drink the water.</p> }
    </app-water-dialog>
  `,
})
export class WaterResultsFormComponent extends WaterForm<WaterSample & { message: string; told: number }> {
  readonly sample = input.required<WaterSample>();
  readonly tests = input.required<QualityTest[]>();
  readonly values = signal<Record<string, number | null>>({});
  readonly uploading = signal(false);
  lab = '';
  reportRef = '';

  set(code: string, v: number | null): void {
    this.values.update((x) => ({ ...x, [code]: v }));
  }

  private given(t: QualityTest): number | null {
    const v = this.values()[t.code];
    return v == null || String(v) === '' ? null : Number(v);
  }

  outside(t: QualityTest): boolean {
    const v = this.given(t);
    return v != null && ((t.low != null && v < t.low) || (t.high != null && v > t.high));
  }

  bad(): string[] {
    return this.tests().filter((t) => this.outside(t)).map((t) => t.en);
  }

  async attach(ev: Event): Promise<void> {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.uploading.set(true);
    const failed = (text: string) => { this.uploading.set(false); this.errors.set([{ fieldId: 'res-report', text: `The report was not added: ${text}` }]); };
    try {
      const pdf = file.type === 'application/pdf';
      this.water.upload(pdf ? file : dataUrlToBlob(await compressPhoto(file)), pdf ? 'report.pdf' : 'report.jpg').subscribe({ next: (r) => { this.reportRef = r.ref; this.uploading.set(false); }, error: (e) => failed(errorText(e)) });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  save(): void {
    if (this.uploading()) return;
    if (!this.fine([[this.lab.trim().length < 2, 'res-lab', 'Name the laboratory'],
      ...this.tests().map((t) => [(t.required && this.given(t) == null) || (this.given(t) ?? 0) < 0, `res-${t.code}`, `Enter the result of ${t.en}`] as [boolean, string, string])])) return;
    const results = this.tests().filter((t) => this.given(t) != null).map((t) => ({ code: t.code, value: String(this.given(t)) }));
    this.send(this.water.post(`/quality/samples/${encodeURIComponent(this.sample().sampleNo)}/results`, { lab: this.lab.trim(), results, reportRef: this.reportRef || null }), 'res-lab');
  }
}
