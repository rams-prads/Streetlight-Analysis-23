import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { UnbilledUse } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { pastMonths } from '../../network-utils';
import { WaterAreaOneComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Water used with permission that no bill covers: fighting a fire, flushing a main, public stand posts (SRS WTR-FR-022). */
@Component({
  selector: 'app-water-unbilled-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaOneComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Add allowed use" saveText="Add it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <div class="wtr-form-grid">
        <pj-field label="Month"><select class="pj-input" name="month" [(ngModel)]="f.month">@for (m of months; track m.value) { <option [value]="m.value">{{ m.label }}</option> }</select></pj-field>
        <pj-field label="DMA" [error]="err('unb-area')"><app-water-area-one fieldId="unb-area" [(value)]="f.areaId" /></pj-field>
        <pj-field label="Used for" [error]="err('unb-use')"><select id="unb-use" class="pj-input" name="use" [(ngModel)]="f.use"><option value="">Choose</option>@for (u of uses(); track u.code) { <option [value]="u.code">{{ u.en }}</option> }</select></pj-field>
        <pj-field label="Water (kL)" hint="1 kL is 1,000 litres" [error]="err('unb-kl')"><input id="unb-kl" class="pj-input short" type="number" min="0" step="0.001" name="kl" [(ngModel)]="f.kl" /></pj-field>
      </div>
      <pj-field label="Note" [optional]="true"><input class="pj-input" name="note" maxlength="300" [(ngModel)]="f.note" autocomplete="off" /></pj-field>
    </app-water-dialog>
  `,
})
export class WaterUnbilledFormComponent extends WaterForm<UnbilledUse> implements OnInit {
  readonly uses = input.required<{ code: string; en: string; te: string }[]>();
  readonly month = input('');
  readonly months = pastMonths(12, true);
  f: any = { month: this.months[0].value, areaId: '', use: '', kl: null, note: '' };

  ngOnInit(): void {
    if (this.months.some((m) => m.value === this.month())) this.f.month = this.month();
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[!f.areaId, 'unb-area', 'Choose the DMA'], [!f.use, 'unb-use', 'Choose what it was used for'], [!(Number(f.kl) > 0), 'unb-kl', 'Enter more than 0 kilolitres']])) return;
    this.send(this.water.post('/losses/unbilled', { ...f, kl: String(f.kl), note: f.note.trim() || null }), 'unb-area');
  }
}
