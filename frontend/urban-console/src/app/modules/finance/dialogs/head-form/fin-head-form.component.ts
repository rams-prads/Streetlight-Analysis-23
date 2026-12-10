import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinHead, FinHeadType } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent } from '../../../../shared/ui';
import { HEAD_KIND, HEAD_TYPE, errorText } from '../../fin-utils';

/** One account in the side panel: read it, or (with the right) add or change it. A code and a type never change once made. */
@Component({
  selector: 'app-fin-head-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, SummaryListComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="head() ? head()!.name : 'Add an account'" (closed)="closed.emit()">
      @if (!canEdit() && head(); as h) {
        <pj-summary-list [rows]="rows(h)" />
      } @else {
        <form class="pj-form-stack" id="fin-head-form" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          @if (!head()) {
            <pj-field label="Account code"><input class="pj-input" name="code" maxlength="20" [(ngModel)]="form.code" autocomplete="off" /></pj-field>
            <pj-field label="Kind of account">
              <select class="pj-input" name="headType" [(ngModel)]="form.headType">
                @for (t of types; track t.value) { <option [value]="t.value">{{ t.label }}</option> }
              </select>
            </pj-field>
          } @else {
            <pj-summary-list [rows]="[{ label: 'Code', value: head()!.code, mono: true }, { label: 'Type', value: typeName[head()!.headType] }]" />
          }
          <pj-field label="Name"><input class="pj-input" name="name" maxlength="200" [(ngModel)]="form.name" autocomplete="off" /></pj-field>
          <pj-field label="Under the group account" hint="The code of a group account of the same type" [optional]="true">
            <input class="pj-input" name="parentCode" maxlength="20" [(ngModel)]="form.parentCode" autocomplete="off" />
          </pj-field>
          <pj-field label="What it is used for" hint="Cash and bank accounts appear in the cash and bank book">
            <select class="pj-input" name="kind" [(ngModel)]="form.kind">
              @for (k of kinds; track k.value) { <option [value]="k.value">{{ k.label }}</option> }
            </select>
          </pj-field>
          <fieldset class="pj-choices">
            <legend>Entries</legend>
            <label class="pj-choice"><input type="radio" name="posting" [value]="true" [(ngModel)]="form.isPosting" /><span>Vouchers post to this account</span></label>
            <label class="pj-choice"><input type="radio" name="posting" [value]="false" [(ngModel)]="form.isPosting" /><span>It is a group heading only</span></label>
          </fieldset>
          @if (head()) {
            <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use</span></label>
          }
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (canEdit()) {
          <button type="submit" form="fin-head-form" class="pj-btn pj-btn-main" [disabled]="busy()">{{ head() ? 'Save the changes' : 'Add the account' }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinHeadFormComponent {
  readonly open = input(false);
  readonly head = input<FinHead | null>(null);
  readonly canEdit = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinHead>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly types = Object.entries(HEAD_TYPE).map(([value, label]) => ({ value, label }));
  readonly kinds = Object.entries(HEAD_KIND).map(([value, label]) => ({ value, label }));
  typeName = HEAD_TYPE;
  form = this.blank();

  constructor() {
    effect(() => {
      const head = this.head();
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = head
          ? { code: head.code, headType: head.headType, name: head.name, parentCode: head.parentCode || '', kind: head.kind, isPosting: head.isPosting, isActive: head.isActive }
          : this.blank();
      });
    });
  }

  private blank() {
    return { code: '', headType: 'EXPENSE' as FinHeadType, name: '', parentCode: '', kind: '', isPosting: true, isActive: true };
  }

  rows(h: FinHead): PjSummaryRow[] {
    return [
      { label: 'Code', value: h.code, mono: true }, { label: 'Type', value: HEAD_TYPE[h.headType] }, { label: 'Used for', value: HEAD_KIND[h.kind] },
      { label: 'Group', value: h.parentCode || 'Top level', mono: !!h.parentCode },
      { label: 'Entries', value: h.isPosting ? 'Vouchers post to it' : 'Group heading only' }, { label: 'Status', value: h.isActive ? 'In use' : 'Closed' },
    ];
  }

  save(): void {
    if (this.form.name.trim().length < 3 || (!this.head() && this.form.code.trim().length < 3)) {
      this.problem.set('Give a code and a name of at least 3 characters.');
      return;
    }
    const f = this.form;
    const common = { name: f.name.trim(), parentCode: f.parentCode.trim() || null, isPosting: f.isPosting, kind: f.kind };
    const head = this.head();
    const request = head
      ? this.fin.put<FinHead>(`/heads/${head.id}`, { ...common, isActive: f.isActive })
      : this.fin.post<FinHead>('/heads', { ...common, code: f.code.trim(), headType: f.headType });
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (h) => {
        this.busy.set(false);
        this.saved.emit(h);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
