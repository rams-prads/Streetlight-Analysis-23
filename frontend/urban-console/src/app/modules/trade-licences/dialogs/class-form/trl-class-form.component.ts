import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlBasis, TrlClass } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

const BASES: { value: TrlBasis; text: string; hint: string }[] = [
  { value: 'AREA_ROAD', text: 'By area and the road in front', hint: 'A rate a sq ft that rises with the width of the road' },
  { value: 'AREA_SCALE', text: 'By size of the premises', hint: 'A rate a sq ft for small, medium and large premises' },
  { value: 'PER_UNIT', text: 'By unit', hint: 'A rate a bed, a seat, a vehicle or a machine' },
];

/** Adds a fee class, or renames one. How a class is charged is fixed once it is added, because its rates depend on it. */
@Component({
  selector: 'app-trl-class-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row() ? 'Class ' + row()!.code : 'Add a fee class'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="trl-class-form" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        @if (!row()) {
          <pj-field label="Code" hint="A letter or two, as in the council's schedule"><input class="pj-input short" name="code" maxlength="10" autocomplete="off" [(ngModel)]="form.code" /></pj-field>
        }
        <pj-field label="Name"><input class="pj-input" name="name" maxlength="120" autocomplete="off" [(ngModel)]="form.name" /></pj-field>
        @if (!row()) {
          <fieldset class="trl-fieldset">
            <legend>How the fee is charged</legend>
            @for (b of bases; track b.value) {
              <label class="pj-choice"><input type="radio" name="basis" [value]="b.value" [(ngModel)]="form.basis" /><span>{{ b.text }}<span class="trl-sub">{{ b.hint }}</span></span></label>
            }
          </fieldset>
        } @else {
          <p>Charged {{ row()!.basisText.toLowerCase() }}. This stays as it is, because the class's rates depend on it.</p>
        }
        @if (form.basis === 'PER_UNIT') {
          <pj-field label="The unit" hint="One word, such as bed, seat or vehicle"><input class="pj-input short" name="unit" maxlength="20" autocomplete="off" [(ngModel)]="form.unit" /></pj-field>
        }
        <pj-field label="For example" hint="A few trades in this class, to help people choose"><input class="pj-input" name="examples" maxlength="200" autocomplete="off" [(ngModel)]="form.examples" /></pj-field>
        @if (row()) {
          <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use</span></label>
          @if (row()!.trades && !form.isActive) { <p class="trl-note">A class with trades in use cannot be taken out of use. Move its trades to another class first.</p> }
        }
      </form>
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-class-form" class="pj-btn pj-btn-main" [disabled]="busy()">{{ row() ? 'Save the changes' : 'Add the class' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlClassFormComponent {
  readonly open = input(false);
  readonly row = input<TrlClass | null>(null);
  readonly closed = output<void>();
  readonly saved = output<TrlClass>();

  private trl = inject(TrlService);
  readonly bases = BASES;
  readonly busy = signal(false);
  readonly problem = signal('');
  form = { code: '', name: '', basis: 'AREA_ROAD' as TrlBasis, unit: '', examples: '', isActive: true };

  constructor() {
    effect(() => {
      const open = this.open();
      const row = this.row();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = row
          ? { code: row.code, name: row.name, basis: row.basis, unit: row.unit ?? '', examples: row.examples ?? '', isActive: row.isActive }
          : { code: '', name: '', basis: 'AREA_ROAD', unit: '', examples: '', isActive: true };
      });
    });
  }

  save(): void {
    const f = this.form;
    const row = this.row();
    const missing: string[] = [];
    if (!row && !/^[A-Za-z0-9]{1,10}$/.test(f.code.trim())) missing.push('a code of letters or numbers');
    if (f.name.trim().length < 3) missing.push('a name of at least 3 characters');
    if (f.basis === 'PER_UNIT' && !f.unit.trim()) missing.push('the unit');
    if (missing.length) {
      this.problem.set(`Give ${missing.join(', ')}.`);
      return;
    }
    const common = { name: f.name.trim(), unit: f.basis === 'PER_UNIT' ? f.unit.trim() : null, examples: f.examples.trim() || null };
    const request = row
      ? this.trl.put<TrlClass>(`/classes/${row.id}`, { ...common, isActive: f.isActive })
      : this.trl.post<TrlClass>('/classes', { ...common, code: f.code.trim().toUpperCase(), basis: f.basis });
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (c) => {
        this.busy.set(false);
        this.saved.emit(c);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
