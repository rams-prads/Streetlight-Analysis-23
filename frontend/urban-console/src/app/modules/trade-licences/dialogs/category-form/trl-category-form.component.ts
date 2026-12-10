import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlCategory, TrlClass, TrlRisk } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/**
 * Adds a trade, or changes one: its fee class, its risk, and whether a licence is issued on payment or only after an
 * inspection within a set number of days. Licences already charged keep the fee they were charged.
 */
@Component({
  selector: 'app-trl-category-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row() ? row()!.name : 'Add a trade'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="trl-category-form" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        @if (!row()) {
          <pj-field label="Code" hint="Letters, numbers and hyphens, such as SHOP-KIRANA"><input class="pj-input" name="code" maxlength="30" autocomplete="off" [(ngModel)]="form.code" /></pj-field>
        } @else {
          <p>Code <span class="pj-mono">{{ row()!.code }}</span></p>
        }
        <pj-field label="Name" hint="As traders call it"><input class="pj-input" name="name" maxlength="150" autocomplete="off" [(ngModel)]="form.name" /></pj-field>
        <pj-field label="Fee class">
          <select class="pj-input" name="class" [(ngModel)]="form.classCode">
            <option value="">Choose a class</option>
            @for (c of usable(); track c.code) { <option [value]="c.code">{{ c.code }}, {{ c.name }}</option> }
          </select>
        </pj-field>
        <fieldset class="trl-fieldset">
          <legend>Risk to people and the neighbourhood</legend>
          @for (r of risks; track r.value) {
            <label class="pj-choice"><input type="radio" name="risk" [value]="r.value" [(ngModel)]="form.risk" /><span>{{ r.text }}</span></label>
          }
        </fieldset>
        <fieldset class="trl-fieldset">
          <legend>How a licence is decided</legend>
          <label class="pj-choice"><input type="radio" name="general" [value]="true" [(ngModel)]="form.isGeneral" /><span>Issued on payment<span class="trl-sub">For shops and offices with little risk</span></span></label>
          <label class="pj-choice"><input type="radio" name="general" [value]="false" [(ngModel)]="form.isGeneral" /><span>Inspected first<span class="trl-sub">An inspector visits before the licence is issued</span></span></label>
          @if (!form.isGeneral) {
            <pj-field label="Decided within" hint="Days from the application"><input class="pj-input short" type="number" min="1" max="90" name="days" [(ngModel)]="form.decideDays" /></pj-field>
          }
        </fieldset>
        @if (row()) {
          <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use for new licences</span></label>
          @if (row()!.classCode !== form.classCode) { <p class="trl-note">Licences already charged keep their fee; the new class applies from the next renewal.</p> }
        }
      </form>
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-category-form" class="pj-btn pj-btn-main" [disabled]="busy()">{{ row() ? 'Save the changes' : 'Add the trade' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlCategoryFormComponent {
  readonly open = input(false);
  readonly row = input<TrlCategory | null>(null);
  readonly classes = input<TrlClass[]>([]);
  readonly closed = output<void>();
  readonly saved = output<TrlCategory>();

  private trl = inject(TrlService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly risks: { value: TrlRisk; text: string }[] = [
    { value: 'LOW', text: 'Low, such as a shop or an office' },
    { value: 'MEDIUM', text: 'Medium, such as a restaurant or a workshop' },
    { value: 'HIGH', text: 'High, such as a fuel store, a hospital or a factory' },
  ];
  form = { code: '', name: '', classCode: '', risk: 'LOW' as TrlRisk, isGeneral: true, decideDays: 7 as number | null, isActive: true };

  /** Classes in use, and the trade's own class even if it has been taken out of use. */
  readonly usable = computed(() => this.classes().filter((c) => c.isActive || c.code === this.row()?.classCode));

  constructor() {
    effect(() => {
      const open = this.open();
      const row = this.row();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = row
          ? { code: row.code, name: row.name, classCode: row.classCode, risk: row.risk, isGeneral: row.isGeneral, decideDays: row.decideDays || 7, isActive: row.isActive }
          : { code: '', name: '', classCode: '', risk: 'LOW', isGeneral: true, decideDays: 7, isActive: true };
      });
    });
  }

  save(): void {
    const f = this.form;
    const row = this.row();
    const missing: string[] = [];
    if (!row && !/^[A-Za-z0-9-]{2,30}$/.test(f.code.trim())) missing.push('a code of letters, numbers or hyphens');
    if (f.name.trim().length < 3) missing.push('a name of at least 3 characters');
    if (!f.classCode) missing.push('the fee class');
    if (!f.isGeneral && (!f.decideDays || f.decideDays < 1 || f.decideDays > 90)) missing.push('the days to decide, from 1 to 90');
    if (missing.length) {
      this.problem.set(`Give ${missing.join(', ')}.`);
      return;
    }
    const common = { name: f.name.trim(), classCode: f.classCode, risk: f.risk, isGeneral: f.isGeneral, decideDays: f.isGeneral ? 0 : Number(f.decideDays) };
    const request = row
      ? this.trl.put<TrlCategory>(`/categories/${row.id}`, { ...common, isActive: f.isActive })
      : this.trl.post<TrlCategory>('/categories', { ...common, code: f.code.trim().toUpperCase() });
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
