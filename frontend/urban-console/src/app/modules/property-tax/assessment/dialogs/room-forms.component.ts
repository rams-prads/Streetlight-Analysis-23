import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Accommodation, AccommodationKind } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { todayIso } from '../../ptx-utils';
import { FLOORS, floorName, sqft } from '../floor-words';

/** Records rooms let to guests, as the owner declares them at the counter. */
@Component({
  selector: 'app-room-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Record guest rooms" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" [error]="err('rm-upin')"><app-ptx-find fieldId="rm-upin" only="BUILT" [(value)]="f.upin" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Kind" [error]="err('rm-kind')"><select id="rm-kind" class="pj-input" name="kind" [(ngModel)]="f.kind"><option value="">Choose</option>@for (k of kinds(); track k.code) { <option [value]="k.code">{{ k.name }}</option> }</select></pj-field>
        <pj-field label="Rooms" [error]="err('rm-rooms')"><input id="rm-rooms" class="pj-input short" type="number" min="1" inputmode="numeric" name="rooms" [(ngModel)]="f.rooms" /></pj-field>
        <pj-field label="Beds" [error]="err('rm-beds')"><input id="rm-beds" class="pj-input short" type="number" min="1" inputmode="numeric" name="beds" [(ngModel)]="f.beds" /></pj-field>
        <pj-field label="Floor"><select class="pj-input" name="floor" [(ngModel)]="f.floorNo">@for (n of floors; track n) { <option [ngValue]="n">{{ floorName(n) }}</option> }</select></pj-field>
        <pj-field label="Area of the rooms (sq ft)" [error]="err('rm-area')"><input id="rm-area" class="pj-input short" type="number" min="1" inputmode="decimal" name="area" [(ngModel)]="f.areaSqft" /></pj-field>
        <pj-field label="Let since" [error]="err('rm-from')"><input id="rm-from" class="pj-input" type="date" name="from" [(ngModel)]="f.startedOn" /></pj-field>
      </div>
      <pj-field label="Note" [optional]="true"><textarea class="pj-input" rows="2" name="note" [(ngModel)]="f.note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class RoomFormComponent extends PtxForm<Accommodation> implements OnInit {
  readonly upin = input('');
  readonly kinds = signal<AccommodationKind[]>([]);
  readonly floors = FLOORS;
  readonly floorName = floorName;
  f = { upin: '', kind: '', rooms: null as number | null, beds: null as number | null, floorNo: 0, areaSqft: null as number | null, startedOn: todayIso(), note: '' };

  ngOnInit(): void {
    this.f.upin = this.upin();
    this.ptx.get<AccommodationKind[]>('/accommodation/kinds').subscribe({ next: (k) => this.kinds.set(k), error: () => this.errors.set([{ fieldId: 'rm-kind', text: 'The kinds could not be loaded. Close this and try again.' }]) });
  }

  save(): void {
    const f = this.f;
    if (!this.fine([
      [!f.upin, 'rm-upin', 'Choose the property'], [!f.kind, 'rm-kind', 'Choose the kind'], [!(Number(f.rooms) >= 1), 'rm-rooms', 'Enter the number of rooms'], [!(Number(f.beds) >= 1), 'rm-beds', 'Enter the number of beds'],
      [!(Number(f.areaSqft) > 0), 'rm-area', 'Enter the area of the rooms'], [!f.startedOn || f.startedOn > todayIso(), 'rm-from', 'Choose a date that is not in the future'],
    ])) return;
    this.send(this.ptx.post<Accommodation>('/accommodation', { ...f, note: f.note.trim() || null }), 'rm-area');
  }
}

/** Accepts a declaration, with the area measured, or refuses it with a reason. */
@Component({
  selector: 'app-room-decide',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    @let a = row();
    <app-ptx-dialog heading="Decide the declaration" [saveText]="accept ? 'Accept it' : 'Refuse it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ a.kindName }} at {{ a.upin }}: {{ a.rooms }} rooms, {{ a.beds }} beds, {{ sqft(a.areaSqft) }} on {{ floorName(a.floorNo).toLowerCase() }}.</p>
      <fieldset class="pj-choices"><legend>Decision</legend>
        <label class="pj-choice"><input type="radio" name="accept" [value]="true" [(ngModel)]="accept" /><span>Accept<span class="ptx-cell-note">These rooms are taxed as guest accommodation from this half-year</span></span></label>
        <label class="pj-choice"><input type="radio" name="accept" [value]="false" [(ngModel)]="accept" /><span>Refuse<span class="ptx-cell-note">The owner is told why</span></span></label>
      </fieldset>
      @if (accept) { <pj-field label="Area measured (sq ft)" [error]="err('rd-area')"><input id="rd-area" class="pj-input short" type="number" min="1" inputmode="decimal" name="area" [(ngModel)]="area" /></pj-field> }
      <pj-field label="Reason" [error]="err('rd-note')"><textarea id="rd-note" class="pj-input" rows="3" name="note" [(ngModel)]="note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class RoomDecideComponent extends PtxForm<Accommodation> implements OnInit {
  readonly row = input.required<Accommodation>();
  readonly sqft = sqft;
  readonly floorName = floorName;
  accept = true;
  area: number | null = null;
  note = '';

  ngOnInit(): void {
    this.area = this.row().areaSqft;
  }

  save(): void {
    if (!this.fine([[this.accept && !(Number(this.area) > 0), 'rd-area', 'Enter the area'], [this.note.trim().length < 3, 'rd-note', 'Give a short reason']])) return;
    this.send(this.ptx.post<Accommodation>(`/accommodation/${encodeURIComponent(this.row().declarationNo)}/decide`, { accept: this.accept, note: this.note.trim(), areaSqft: this.accept ? Number(this.area) : null }), 'rd-note');
  }
}

/** Notes rooms offered on a booking site, to be compared with what owners declared. */
@Component({
  selector: 'app-listing-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Note rooms on offer" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-muted">Rooms seen on a booking site or a board. If the owner has not declared them, they show under To check.</p>
      <div class="ptx-form-grid">
        <pj-field label="Seen on" hint="The site or the survey" [error]="err('ls-site')"><input id="ls-site" class="pj-input" name="site" maxlength="60" [(ngModel)]="f.platform" autocomplete="off" /></pj-field>
        <pj-field label="Its number there" [error]="err('ls-ref')"><input id="ls-ref" class="pj-input" name="ref" maxlength="120" [(ngModel)]="f.listingRef" autocomplete="off" /></pj-field>
      </div>
      <pj-field label="Name on offer" [error]="err('ls-title')"><input id="ls-title" class="pj-input" name="title" maxlength="200" [(ngModel)]="f.title" autocomplete="off" /></pj-field>
      <pj-field label="Rooms" [optional]="true"><input class="pj-input short" type="number" min="1" inputmode="numeric" name="rooms" [(ngModel)]="f.rooms" /></pj-field>
      <pj-field label="Property" hint="Leave empty if you do not know it yet" [optional]="true"><app-ptx-find fieldId="ls-upin" [(value)]="f.upin" /></pj-field>
    </app-ptx-dialog>
  `,
})
export class ListingFormComponent extends PtxForm<{ added: number; matched: number; alreadyKnown: number }> {
  f = { platform: '', listingRef: '', title: '', rooms: null as number | null, upin: '' };

  save(): void {
    const f = this.f;
    if (!this.fine([[f.platform.trim().length < 2, 'ls-site', 'Say where it was seen'], [!f.listingRef.trim(), 'ls-ref', 'Enter its number or link'], [f.title.trim().length < 3, 'ls-title', 'Enter the name on offer']])) return;
    this.send(this.ptx.post('/accommodation/listings', { listings: [{ platform: f.platform.trim(), listingRef: f.listingRef.trim(), title: f.title.trim(), rooms: f.rooms || null, upin: f.upin || null }] }), 'ls-site');
  }
}
