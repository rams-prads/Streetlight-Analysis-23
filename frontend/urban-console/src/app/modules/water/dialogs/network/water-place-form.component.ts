import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConnectionPlace } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WaterAreaOneComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Where a connection is on the network, and whether it serves one home or a whole building (SRS WTR-FR-001). */
@Component({
  selector: 'app-water-place-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaOneComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Place on the network" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="DMA" hint="Leave it to the map unless the pipe comes from elsewhere"><app-water-area-one fieldId="plc-dma" empty="From its place on the map" [(value)]="dmaId" /></pj-field>
      <fieldset class="pj-choices"><legend>It serves</legend>
        <label class="pj-choice"><input type="radio" name="serves" value="UNIT" [(ngModel)]="serves" /><span>One home or shop</span></label>
        <label class="pj-choice"><input type="radio" name="serves" value="BUILDING" [(ngModel)]="serves" /><span>A whole building, through one bulk connection</span></label>
      </fieldset>
      @if (serves === 'BUILDING') { <pj-field label="Name of the building" [error]="err('plc-building')"><input id="plc-building" class="pj-input" name="building" maxlength="200" [(ngModel)]="building" autocomplete="off" /></pj-field> }
    </app-water-dialog>
  `,
})
export class WaterPlaceFormComponent extends WaterForm<{ message?: string }> implements OnInit {
  readonly consumerNo = input.required<string>();
  readonly place = input.required<ConnectionPlace>();
  dmaId = '';
  serves: 'UNIT' | 'BUILDING' = 'UNIT';
  building = '';

  ngOnInit(): void {
    const p = this.place();
    this.dmaId = p.how === 'STAFF' ? p.dma?.id || '' : '';
    this.serves = p.serves;
    this.building = p.buildingName || '';
  }

  save(): void {
    if (!this.fine([[this.serves === 'BUILDING' && this.building.trim().length < 2, 'plc-building', 'Name the building']])) return;
    this.send(this.water.put(`/network/connections/${encodeURIComponent(this.consumerNo())}`, { dmaId: this.dmaId || null, serves: this.serves, buildingName: this.serves === 'BUILDING' ? this.building.trim() : null }), 'plc-dma');
  }
}
