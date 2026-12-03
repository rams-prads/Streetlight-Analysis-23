import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinCodeName } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Adds or renames a fund or a civic function: a short code and a name. */
@Component({
  selector: 'app-fin-code-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row() ? row()!.name : 'Add a ' + noun()" (closed)="closed.emit()">
      <form class="pj-form-stack" [id]="'fin-code-' + noun()" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (!row()) {
          <pj-field label="Short code" hint="Letters and numbers; it appears in voucher numbers"><input class="pj-input short" name="code" maxlength="20" [(ngModel)]="form.code" autocomplete="off" /></pj-field>
        } @else {
          <p>Code <span class="pj-mono">{{ row()!.code }}</span></p>
        }
        <pj-field label="Name"><input class="pj-input" name="name" maxlength="120" [(ngModel)]="form.name" autocomplete="off" /></pj-field>
        @if (row()) { <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use</span></label> }
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" [attr.form]="'fin-code-' + noun()" class="pj-btn pj-btn-main" [disabled]="busy()">{{ row() ? 'Save the changes' : 'Add the ' + noun() }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinCodeFormComponent {
  readonly open = input(false);
  readonly row = input<FinCodeName | null>(null);
  /** "fund" or "function". */
  readonly noun = input.required<string>();
  /** The list's address, "/funds" or "/functions". */
  readonly path = input.required<string>();
  readonly closed = output<void>();
  readonly saved = output<FinCodeName>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  form = { code: '', name: '', isActive: true };

  constructor() {
    effect(() => {
      const row = this.row();
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = row ? { code: row.code, name: row.name, isActive: row.isActive } : { code: '', name: '', isActive: true };
      });
    });
  }

  save(): void {
    const { code, name, isActive } = this.form;
    if (name.trim().length < 3 || (!this.row() && !code.trim())) {
      this.problem.set('Give a code and a name of at least 3 characters.');
      return;
    }
    const row = this.row();
    const request = row
      ? this.fin.put<FinCodeName>(`${this.path()}/${row.id}`, { name: name.trim(), isActive })
      : this.fin.post<FinCodeName>(this.path(), { code: code.trim(), name: name.trim() });
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
