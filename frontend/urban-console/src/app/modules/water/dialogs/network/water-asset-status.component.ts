import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AssetStatus, WaterAsset } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** What was found when a hydrant, valve or meter was checked. Fire NOC sees a hydrant's state at once (SRS WTR-FR-034). */
@Component({
  selector: 'app-water-asset-status',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="'Check of ' + asset().name" saveText="Save the check" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <fieldset class="pj-choices"><legend>What you found</legend>
        <label class="pj-choice"><input type="radio" name="status" value="WORKING" [(ngModel)]="status" /><span>It works</span></label>
        <label class="pj-choice"><input type="radio" name="status" value="NOT_WORKING" [(ngModel)]="status" /><span>It does not work</span></label>
        @if (canRetire()) { <label class="pj-choice"><input type="radio" name="status" value="RETIRED" [(ngModel)]="status" /><span>It is taken out for good</span></label> }
      </fieldset>
      <pj-field [label]="status === 'WORKING' ? 'Note' : 'What is wrong'" [optional]="status === 'WORKING'" [error]="err('chk-note')"><textarea id="chk-note" class="pj-input" rows="2" maxlength="500" name="note" [(ngModel)]="note"></textarea></pj-field>
      @if (asset().kind === 'HYDRANT') { <p class="pj-citizen-note">Fire NOC shows this on its map and counts only hydrants that work.</p> }
    </app-water-dialog>
  `,
})
export class WaterAssetStatusComponent extends WaterForm<WaterAsset> implements OnInit {
  readonly asset = input.required<WaterAsset>();
  readonly canRetire = input(false);
  status: AssetStatus = 'WORKING';
  note = '';

  ngOnInit(): void {
    this.status = this.asset().status;
  }

  save(): void {
    if (!this.fine([[this.status !== 'WORKING' && this.note.trim().length < 5, 'chk-note', 'Say what is wrong (5 letters or more)']])) return;
    this.send(this.water.post(`/network/assets/${encodeURIComponent(this.asset().assetNo)}/status`, { status: this.status, note: this.note.trim() || null }), 'chk-note');
  }
}
