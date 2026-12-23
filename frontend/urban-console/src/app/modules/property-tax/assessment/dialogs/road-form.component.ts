import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RoadFact } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { compressPhoto, dataUrlToBlob, errorText } from '../../ptx-utils';

/** Records the road measured on site, in place of what the map says, with a photo. */
@Component({
  selector: 'app-road-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Measured on site" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" [error]="err('rd-upin')"><app-ptx-find fieldId="rd-upin" [(value)]="upin" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Road" [optional]="true"><input class="pj-input" name="road" maxlength="150" [(ngModel)]="f.roadName" autocomplete="off" /></pj-field>
        <pj-field label="Width (ft)" [error]="err('rd-width')"><input id="rd-width" class="pj-input short" type="number" min="1" max="500" step="0.1" inputmode="decimal" name="width" [(ngModel)]="f.widthFt" /></pj-field>
        <pj-field label="Frontage (ft)" [optional]="true"><input class="pj-input short" type="number" min="1" step="0.1" inputmode="decimal" name="front" [(ngModel)]="f.frontageFt" /></pj-field>
      </div>
      <label class="pj-choice"><input type="checkbox" name="corner" [(ngModel)]="f.isCorner" /><span>It is a corner plot, with roads on two sides</span></label>
      <pj-field label="How it was measured" [error]="err('rd-why')"><textarea id="rd-why" class="pj-input" rows="3" name="why" [(ngModel)]="f.reason"></textarea></pj-field>
      <pj-field label="Photo" [optional]="true"><input class="pj-input" type="file" accept="image/*" capture="environment" (change)="pick($event)" /></pj-field>
      @if (photo(); as src) { <img class="ptx-photo" [src]="src" alt="The road as photographed" /> }
      <p class="ptx-muted">The tax does not change yet. A revenue officer uses the new road from the list.</p>
    </app-ptx-dialog>
  `,
})
export class RoadFormComponent extends PtxForm<RoadFact> implements OnInit {
  readonly row = input<RoadFact | null>(null);
  readonly photo = signal('');
  upin = '';
  f = { roadName: '', widthFt: null as number | null, isCorner: false, frontageFt: null as number | null, reason: '' };

  ngOnInit(): void {
    const r = this.row();
    if (!r) return;
    this.upin = r.upin || '';
    Object.assign(this.f, { roadName: r.roadName || '', widthFt: r.widthFt, isCorner: r.corner, frontageFt: r.frontageFt });
  }

  async pick(e: Event): Promise<void> {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (file) this.photo.set(await compressPhoto(file));
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[!this.upin, 'rd-upin', 'Choose the property'], [!(Number(f.widthFt) > 0), 'rd-width', 'Enter the width'], [f.reason.trim().length < 10, 'rd-why', 'Say how it was measured (10 letters or more)']])) return;
    const post = (photo: string | null) => this.send(this.ptx.post<RoadFact>(`/roads/${encodeURIComponent(this.upin)}/override`, {
      roadName: f.roadName.trim() || null, widthFt: Number(f.widthFt), isCorner: f.isCorner, frontageFt: f.frontageFt || null, reason: f.reason.trim(), photo }), 'rd-width');
    if (!this.photo()) return post(null);
    this.busy.set(true);
    this.ptx.upload(dataUrlToBlob(this.photo()), 'road.jpg').subscribe({
      next: (r) => post(r.ref),
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'rd-why', text: `The photo was not sent: ${errorText(e)}` }]); },
    });
  }
}
