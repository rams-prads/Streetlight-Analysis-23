import { Component, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterDrive } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { plural } from '../../call-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Close a search with what was found (SRS WTR-FR-023). */
@Component({
  selector: 'app-water-drive-done',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="'Finish the search of ' + drive().area.name" saveText="Finish it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="pj-citizen-note">Logged in this search: {{ plural(drive().leaks, 'leak') }} and {{ plural(drive().illegal, 'illegal connection') }}. Log anything still missing before you finish.</p>
      <pj-field label="What you found" [error]="err('done-text')"><textarea id="done-text" class="pj-input" rows="3" maxlength="1000" name="findings" [(ngModel)]="findings"></textarea></pj-field>
    </app-water-dialog>
  `,
})
export class WaterDriveDoneComponent extends WaterForm<WaterDrive> {
  readonly drive = input.required<WaterDrive>();
  readonly plural = plural;
  findings = '';

  save(): void {
    if (!this.fine([[this.findings.trim().length < 5, 'done-text', 'Say what you found (5 letters or more)']])) return;
    this.send(this.water.post(`/losses/drives/${encodeURIComponent(this.drive().driveNo)}/done`, { findings: this.findings.trim() }), 'done-text');
  }
}
