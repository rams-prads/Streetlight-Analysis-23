import { Component, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxAccess } from '../../../../core/models/ptx.model';
import { BuilderProject, BuilderUnit } from '../../../../core/models/ptx-more.model';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { todayIso } from '../../ptx-utils';
import { floorName, sqft, sqyd } from '../floor-words';

interface UnitRow {
  unitNo: string;
  floorNo: number;
  builtupSqft: number | null;
}

/** Starts an apartment project: the builder is taxed on every unsold flat, and each flat leaves it when it is sold. */
@Component({
  selector: 'app-builder-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, IconComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Start an apartment project" saveText="Start it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="The builder’s property" [error]="err('bp-upin')"><app-ptx-find fieldId="bp-upin" only="BUILT" [(value)]="f.upin" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Name of the building" [error]="err('bp-name')"><input id="bp-name" class="pj-input" name="name" maxlength="150" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
        <pj-field label="Shared area (sq ft)" hint="Stairs, lifts and corridors"><input class="pj-input short" type="number" min="0" inputmode="decimal" name="common" [(ngModel)]="f.commonAreaSqft" /></pj-field>
      </div>
      <fieldset class="pj-choices"><legend>Land and shared area are divided</legend>
        <label class="pj-choice"><input type="radio" name="rule" value="BY_AREA" [(ngModel)]="f.shareRule" /><span>By the size of each flat</span></label>
        <label class="pj-choice"><input type="radio" name="rule" value="EQUAL" [(ngModel)]="f.shareRule" /><span>Equally</span></label>
      </fieldset>
      <h3 class="ptx-pay-sub">Flats</h3>
      <div class="ptx-form-grid">
        <pj-field label="Used for"><select class="pj-input" name="use" [(ngModel)]="usage"><option value="">Choose</option>@for (c of access().codes.USAGE; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
        <pj-field label="Construction"><select class="pj-input" name="con" [(ngModel)]="construction"><option value="">Choose</option>@for (c of access().codes.CONSTRUCTION; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
      </div>
      <div class="ptx-form-grid">
        <pj-field label="From floor"><input class="pj-input short" type="number" min="0" max="60" inputmode="numeric" name="g1" [(ngModel)]="make.from" /></pj-field>
        <pj-field label="To floor"><input class="pj-input short" type="number" min="0" max="60" inputmode="numeric" name="g2" [(ngModel)]="make.to" /></pj-field>
        <pj-field label="Flats on each"><input class="pj-input short" type="number" min="1" max="50" inputmode="numeric" name="g3" [(ngModel)]="make.each" /></pj-field>
        <pj-field label="Area of each (sq ft)"><input class="pj-input short" type="number" min="1" inputmode="decimal" name="g4" [(ngModel)]="make.area" /></pj-field>
      </div>
      <button type="button" class="pj-btn pj-btn-secondary" (click)="list()"><app-icon name="ri-list-check-2" [size]="18"></app-icon> List these flats</button>
      <div id="bp-units" tabindex="-1">
        @if (err('bp-units'); as e) { <p class="pj-field-error">{{ e }}</p> }
        @if (rows().length) {
          <div class="ptx-scroll-box"><table class="pj-table"><caption class="pj-sr-only">Flats</caption><thead><tr><th scope="col">Flat</th><th scope="col">Floor</th><th scope="col" class="pj-num">Area (sq ft)</th><th scope="col"><span class="pj-sr-only">Remove</span></th></tr></thead>
            <tbody>@for (r of rows(); track r; let i = $index) {
              <tr><td><input class="pj-input" [attr.aria-label]="'Flat ' + (i + 1) + ' number'" [name]="'u' + i" maxlength="30" [(ngModel)]="r.unitNo" /></td><td>{{ floorName(r.floorNo) }}</td>
                <td class="pj-num"><input class="pj-input short" type="number" min="1" [attr.aria-label]="'Area of flat ' + r.unitNo" [name]="'a' + i" [(ngModel)]="r.builtupSqft" /></td>
                <td><button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" [attr.aria-label]="'Remove flat ' + r.unitNo" (click)="drop(i)"><app-icon name="ri-delete-bin-line" [size]="18"></app-icon></button></td></tr>
            }</tbody></table></div>
          <p class="ptx-muted">{{ rows().length }} flats. Until each is sold, it is taxed in the builder’s name.</p>
        }
      </div>
    </app-ptx-dialog>
  `,
})
export class BuilderFormComponent extends PtxForm<BuilderProject> {
  readonly access = input.required<PtxAccess>();
  readonly floorName = floorName;
  readonly rows = signal<UnitRow[]>([]);
  f = { upin: '', name: '', commonAreaSqft: 0, shareRule: 'BY_AREA' };
  usage = 'RESIDENTIAL';
  construction = '';
  make = { from: 1, to: 1, each: 4, area: null as number | null };

  /** Adds flats floor by floor, numbered 101, 102 … as buildings here are; a number already listed is left alone. */
  list(): void {
    const { from, to, each, area } = this.make;
    if (!(to >= from && each >= 1 && Number(area) > 0) || (to - from + 1) * each > 500) {
      this.errors.set([{ fieldId: 'bp-units', text: 'Give the floors, the flats on each and their area' }]);
      return;
    }
    this.errors.set([]);
    const have = new Set(this.rows().map((r) => r.unitNo.trim().toUpperCase()));
    const add: UnitRow[] = [];
    for (let floorNo = from; floorNo <= to; floorNo++) {
      for (let n = 1; n <= each; n++) add.push({ unitNo: `${floorNo || 'G'}${String(n).padStart(2, '0')}`, floorNo, builtupSqft: Number(area) });
    }
    this.rows.update((r) => [...r, ...add.filter((u) => !have.has(u.unitNo))]);
  }

  drop(i: number): void {
    this.rows.update((r) => r.filter((_, n) => n !== i));
  }

  save(): void {
    const rows = this.rows();
    const names = rows.map((r) => r.unitNo.trim().toUpperCase());
    const wrong = rows.length < 2 ? 'List at least two flats' : !this.usage || !this.construction ? 'Choose the use and the construction of the flats'
      : names.some((n) => !n) || rows.some((r) => !(Number(r.builtupSqft) > 0)) ? 'Every flat needs a number and an area' : new Set(names).size < names.length ? 'Two flats have the same number' : '';
    if (!this.fine([[!this.f.upin, 'bp-upin', 'Choose the property'], [this.f.name.trim().length < 3, 'bp-name', 'Enter the name of the building'], [!!wrong, 'bp-units', wrong]])) return;
    this.send(this.ptx.post<BuilderProject>('/builder-projects', { ...this.f, name: this.f.name.trim(), commonAreaSqft: Number(this.f.commonAreaSqft) || 0,
      units: rows.map((r, i) => ({ unitNo: names[i], floorNo: r.floorNo, usageCode: this.usage, constructionCode: this.construction, builtupSqft: Number(r.builtupSqft) })) }), 'bp-units');
  }
}

/** Records the sale of a flat: it gets its own property number, owner and tax. */
@Component({
  selector: 'app-unit-sale',
  standalone: true,
  imports: [FormsModule, FieldComponent, IconComponent, PtxDialogComponent],
  template: `
    @let u = unit();
    <app-ptx-dialog [heading]="'Record the sale of flat ' + u.unitNo" saveText="Give it its own number" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ project().name }}, {{ floorName(u.floorNo).toLowerCase() }}. {{ sqft(u.builtupSqft) }}, with {{ sqyd(u.landShareSqyd) }} of the land and {{ sqft(u.commonShareSqft) }} of the shared area.</p>
      <div class="ptx-form-grid">
        <pj-field label="Deed number" [error]="err('us-deed')"><input id="us-deed" class="pj-input" name="deed" maxlength="120" [(ngModel)]="deedNo" autocomplete="off" /></pj-field>
        <pj-field label="Deed date" [error]="err('us-date')"><input id="us-date" class="pj-input" type="date" name="date" [(ngModel)]="deedDate" /></pj-field>
      </div>
      <h3 class="ptx-pay-sub">Buyers</h3>
      @for (b of buyers; track b; let i = $index) {
        <div class="ptx-form-grid">
          <pj-field label="Name" [error]="i === 0 ? err('us-buyer') : ''"><input [id]="i === 0 ? 'us-buyer' : 'us-buyer-' + i" class="pj-input" [name]="'n' + i" maxlength="150" [(ngModel)]="b.fullName" autocomplete="off" /></pj-field>
          <pj-field label="Mobile number"><input class="pj-input" type="tel" [name]="'m' + i" maxlength="10" [(ngModel)]="b.mobileNumber" autocomplete="off" /></pj-field>
          @if (buyers.length > 1) { <pj-field label="Share (%)"><input class="pj-input short" type="number" min="0" max="100" [name]="'s' + i" [(ngModel)]="b.sharePercent" /></pj-field> }
        </div>
      }
      <button type="button" class="pj-btn pj-btn-tertiary" (click)="add()"><app-icon name="ri-add-line" [size]="18"></app-icon> Add another buyer</button>
    </app-ptx-dialog>
  `,
})
export class UnitSaleComponent extends PtxForm<{ newUpin: string; project: BuilderProject }> {
  readonly project = input.required<BuilderProject>();
  readonly unit = input.required<BuilderUnit>();
  readonly floorName = floorName;
  readonly sqft = sqft;
  readonly sqyd = sqyd;
  deedNo = '';
  deedDate = todayIso();
  buyers: { fullName: string; mobileNumber: string; sharePercent: number | null }[] = [{ fullName: '', mobileNumber: '', sharePercent: null }];

  add(): void {
    this.buyers.push({ fullName: '', mobileNumber: '', sharePercent: null });
  }

  save(): void {
    const buyers = this.buyers.filter((b) => b.fullName.trim());
    const phone = (m: string) => !m.trim() || /^[6-9]\d{9}$/.test(m.trim());
    if (!this.fine([[this.deedNo.trim().length < 2, 'us-deed', 'Enter the deed number'], [!this.deedDate || this.deedDate > todayIso(), 'us-date', 'Choose a date that is not in the future'],
      [!buyers.length || buyers.some((b) => b.fullName.trim().length < 2), 'us-buyer', 'Enter the buyer’s name'], [!buyers.every((b) => phone(b.mobileNumber)), 'us-buyer', 'Enter a 10-digit mobile number']])) return;
    this.send(this.ptx.post(`/builder-projects/${encodeURIComponent(this.project().projectNo)}/units/${encodeURIComponent(this.unit().unitNo)}/sell`, { deedNo: this.deedNo.trim(), deedDate: this.deedDate,
      buyers: buyers.map((b) => ({ fullName: b.fullName.trim(), mobileNumber: b.mobileNumber.trim() || null, sharePercent: buyers.length > 1 ? b.sharePercent : null })) }), 'us-deed');
  }
}
