import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../../core/models/ptx.model';
import { WaterCrew } from '../../../../core/models/water.model';
import { WaterDrive } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { FieldComponent } from '../../../../shared/ui';
import { monthName, percentText } from '../../network-utils';
import { localInput } from '../../call-utils';
import { todayIso } from '../../water-utils';
import { WaterAreaOneComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Send a crew to search one DMA for leaks and illegal connections (SRS WTR-FR-023). */
@Component({
  selector: 'app-water-drive-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaOneComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Start a search" saveText="Start it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      @if (from(); as x) { <p class="pj-citizen-note">{{ x.name }} lost {{ percentText(x.percent) }} of its water in {{ monthName(x.month) }}.</p> }
      @else { <pj-field label="DMA to search" [error]="err('drv-area')"><app-water-area-one fieldId="drv-area" [(value)]="f.areaId" /></pj-field> }
      <div class="wtr-form-grid">
        <pj-field label="Crew" [optional]="true" [hint]="failed() ? 'The crews could not be loaded. You can start without one' : ''"><select class="pj-input" name="crew" [(ngModel)]="f.crewId"><option value="">Decide later</option>@for (k of crews(); track k.id) { <option [value]="k.id">{{ k.name }}</option> }</select></pj-field>
        <pj-field label="Search done by" [error]="err('drv-due')"><input id="drv-due" class="pj-input" type="date" name="due" [min]="today" [(ngModel)]="f.dueOn" /></pj-field>
      </div>
      <pj-field label="What to look for" [optional]="true"><textarea class="pj-input" rows="2" maxlength="1000" name="note" [(ngModel)]="f.note"></textarea></pj-field>
    </app-water-dialog>
  `,
})
export class WaterDriveFormComponent extends WaterForm<WaterDrive> implements OnInit {
  /** The monthly balance that calls for the search, when it starts from there. */
  readonly from = input<{ areaId: string; name: string; month: string; percent: number | null } | null>(null);
  readonly percentText = percentText;
  readonly monthName = monthName;
  readonly today = todayIso();
  readonly crews = signal<WaterCrew[]>([]);
  readonly failed = signal(false);
  private api = inject(WaterService);
  f: any = { areaId: '', crewId: '', dueOn: localInput(24 * 14).slice(0, 10), note: '' };

  ngOnInit(): void {
    this.f.areaId = this.from()?.areaId || '';
    this.api.get<Page<WaterCrew>>('/crews', { limit: 100 }).subscribe({ next: (p) => this.crews.set(p.items.filter((k) => k.isActive)), error: () => this.failed.set(true) });
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[!f.areaId, 'drv-area', 'Choose the DMA'], [!f.dueOn || f.dueOn < this.today, 'drv-due', 'Choose today or a later day']])) return;
    this.send(this.water.post('/losses/drives', { areaId: f.areaId, month: this.from()?.month || null, crewId: f.crewId || null, dueOn: f.dueOn, note: f.note.trim() || null }), this.from() ? 'drv-due' : 'drv-area');
  }
}
