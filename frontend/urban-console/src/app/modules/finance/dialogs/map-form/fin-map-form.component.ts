import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinHead, FinMapRow, FinModuleCode } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** Chooses the Finance account one kind of module money goes to. */
@Component({
  selector: 'app-fin-map-form',
  standalone: true,
  imports: [SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.label" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-map" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p class="fin-note">{{ row()?.sourceCode }}@if (hint()) { · {{ hint() }} }</p>
        <pj-field label="Goes to the account">
          <app-fin-head-picker [head]="head()" (headChange)="head.set($event)" [query]="query()" />
        </pj-field>
        <p class="fin-note">Vouchers already posted do not change. Entries waiting in suspense move over when you press “Move out of suspense”.</p>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-map" class="pj-btn pj-btn-main" [disabled]="busy() || !head()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinMapFormComponent {
  readonly open = input(false);
  readonly module = input<FinModuleCode>('PTX');
  readonly row = input<FinMapRow | null>(null);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly head = signal<FinHead | null>(null);
  readonly query = signal<{ [k: string]: any }>({});
  readonly hint = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');

  constructor() {
    effect(() => {
      const row = this.row();
      const open = this.open();
      untracked(() => {
        if (!open || !row) return;
        this.problem.set('');
        this.head.set(row.accountHeadId ? ({ id: row.accountHeadId, code: row.accountCode, name: row.accountName } as FinHead) : null);
        const money = row.sourceCode.startsWith('MODE:');
        const suspense = row.sourceCode === 'SUSPENSE';
        this.query.set(money ? { cashOnly: true } : suspense ? { kind: 'SUSPENSE' } : {});
        this.hint.set(money ? 'only cash, cheque, online and bank accounts' : suspense ? 'only suspense accounts' : '');
      });
    });
  }

  save(): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/postings/map', { module: this.module(), sourceCode: this.row()!.sourceCode, accountHeadId: this.head()!.id }).subscribe({
      next: () => {
        this.busy.set(false);
        this.saved.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
