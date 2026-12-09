import { Component, effect, input, output, signal, untracked } from '@angular/core';
import { Observable } from 'rxjs';
import { FinHead } from '../../../../core/models/fin.model';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

export interface FinField {
  key: string;
  label: string;
  type?: 'text' | 'number' | 'date' | 'month' | 'select' | 'textarea' | 'head' | 'csv' | 'checkbox';
  options?: { value: string; label: string }[];
  hint?: string;
  optional?: boolean;
  /** For account pickers, e.g. { headType: 'LIABILITY' }. */
  query?: { [key: string]: any };
  max?: string;
  show?: (values: Record<string, any>) => boolean;
}

export interface FinForm {
  heading: string;
  submit: string;
  fields: FinField[];
  note?: string;
  /** What the fields start with; account fields take a FinHead. */
  values?: Record<string, any>;
  send: (values: Record<string, any>) => Observable<unknown>;
  /** What to say on the page once it is done. */
  done: (result: any) => string;
}

/** The side panel every add and edit form of the registers uses: fields in, one request out, refusals shown on the form. */
@Component({
  selector: 'app-fin-form-panel',
  standalone: true,
  imports: [SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="form()?.heading || ''" (closed)="closed.emit()">
      @if (form(); as f) {
        <form class="pj-form-stack" id="fin-generic" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          @if (f.note) { <p class="fin-note">{{ f.note }}</p> }
          @for (x of f.fields; track x.key) {
            @if (!x.show || x.show(values())) {
              @if (x.type === 'checkbox') {
                <label class="fin-check"><input type="checkbox" [checked]="!!values()[x.key]" (change)="set(x.key, $any($event.target).checked)" /> {{ x.label }}</label>
              } @else {
                <pj-field [label]="x.label" [hint]="x.hint || ''" [optional]="!!x.optional">
                  @switch (x.type) {
                    @case ('select') {
                      <select class="pj-input" (change)="set(x.key, $any($event.target).value)">
                        @if (!values()[x.key]) { <option value="" selected>Choose</option> }
                        @for (o of x.options || []; track o.value) { <option [value]="o.value" [selected]="values()[x.key] === o.value">{{ o.label }}</option> }
                      </select>
                    }
                    @case ('textarea') { <textarea class="pj-input" rows="4" [value]="values()[x.key] || ''" (input)="set(x.key, $any($event.target).value)"></textarea> }
                    @case ('head') { <app-fin-head-picker [head]="values()[x.key] || null" (headChange)="set(x.key, $event)" [query]="x.query || {}" /> }
                    @case ('csv') { <input class="pj-input" type="file" accept=".csv,text/csv" (change)="read(x.key, $any($event.target))" /> }
                    @case ('number') { <input class="pj-input fin-amount" type="number" step="any" min="0" [value]="values()[x.key] ?? ''" (input)="set(x.key, $any($event.target).value)" /> }
                    @default { <input class="pj-input" [type]="x.type || 'text'" [attr.max]="x.max || null" [value]="values()[x.key] || ''" (input)="set(x.key, $any($event.target).value)" autocomplete="off" /> }
                  }
                </pj-field>
              }
            }
          }
          @if (rows()) { <p class="fin-note">{{ rows() }} rows read from the file.</p> }
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-generic" class="pj-btn pj-btn-main" [disabled]="busy()">{{ form()?.submit }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinFormPanelComponent {
  readonly form = input<FinForm | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  /** The sentence to show once the request has gone through. */
  readonly saved = output<string>();

  readonly values = signal<Record<string, any>>({});
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly rows = signal(0);
  private shown: FinForm | null = null;

  constructor() {
    effect(() => {
      const form = this.form();
      const open = this.open();
      untracked(() => {
        if (!open) {
          this.shown = null;
          return;
        }
        // lists of choices may arrive after the panel opens: only a new form starts afresh
        if (!form || this.shown?.heading === form.heading) return;
        this.shown = form;
        this.values.set({ ...(form.values || {}) });
        this.problem.set('');
        this.rows.set(0);
      });
    });
  }

  set(key: string, value: any): void {
    this.values.update((v) => ({ ...v, [key]: value }));
  }

  read(key: string, box: HTMLInputElement): void {
    const file = box.files?.[0];
    if (!file) return;
    file.text().then((text) => {
      this.set(key, text);
      this.rows.set(Math.max(0, text.split(/\r?\n/).filter((l) => l.trim()).length - 1));
    });
  }

  save(): void {
    const form = this.form();
    if (!form) return;
    const out: Record<string, any> = {};
    for (const x of form.fields) {
      if (x.show && !x.show(this.values())) continue;
      let value = this.values()[x.key];
      if (x.type === 'head') value = (value as FinHead | null)?.id;
      if (x.type === 'checkbox') value = !!value;
      else if (value === '' || value === undefined || value === null) {
        if (!x.optional) {
          this.problem.set(`${x.label}: fill this in.`);
          return;
        }
        value = null;
      }
      out[x.key] = value;
    }
    this.busy.set(true);
    this.problem.set('');
    form.send(out).subscribe({
      next: (result) => {
        this.busy.set(false);
        this.saved.emit(form.done(result));
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
