import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinService } from '../../../../core/services/fin.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { FieldComponent, SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

interface Row { key: number; account: string; national: string; }

/** The city's code on the national platform, and which national head an account goes under where its own code does not say so. */
@Component({
  selector: 'app-fin-national-setup',
  standalone: true,
  imports: [IconComponent, SidePanelComponent, FieldComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" heading="National platform" (closed)="closed.emit()">
      <div class="pj-form-stack">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (setup(); as s) {
          <pj-field label="The city’s code on the platform"><input class="pj-input" maxlength="30" [value]="city()" (input)="city.set($any($event.target).value)" autocomplete="off" /></pj-field>
          <h3 class="fin-subhead">Accounts and national heads</h3>
          <p class="fin-note">An account goes under the national head its first three digits name. Add a line only where they differ.</p>
          @if (s.unplaced.length) {
            <div class="fin-problem">No national head yet for:
              <ul>@for (h of s.unplaced; track h.code) { <li>{{ h.name }} ({{ h.code }}) <button type="button" class="pj-link" (click)="add(h.code)">Choose one</button></li> }</ul>
            </div>
          }
          @for (r of rows(); track r.key) {
            <fieldset class="pj-form-stack fin-ask">
              <legend class="pj-sr-only">Accounts beginning {{ r.account || 'new' }}</legend>
              <pj-field label="Accounts beginning with"><input class="pj-input" maxlength="20" [value]="r.account" (input)="r.account = $any($event.target).value.trim()" autocomplete="off" /></pj-field>
              <pj-field label="Go under">
                <select class="pj-input" (change)="r.national = $any($event.target).value">
                  <option value="" [selected]="!r.national">Choose</option>
                  @for (h of s.heads; track h.code) { <option [value]="h.code" [selected]="h.code === r.national">{{ h.code }} · {{ h.name }}</option> }
                </select>
              </pj-field>
              <button type="button" class="pj-btn pj-btn-tertiary" (click)="remove(r.key)">Remove</button>
            </fieldset>
          }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="add('')"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a line</button>
        } @else if (!problem()) { <pj-skeleton shape="block" height="12rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || !setup()" (click)="save()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinNationalSetupComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly setup = signal<any>(null);
  readonly city = signal('');
  readonly rows = signal<Row[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  private next = 0;

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.fin.get<any>('/national-setup').subscribe({
          next: (s) => {
            this.setup.set(s);
            this.city.set(s.cityCode || '');
            this.rows.set(s.map.map((m: any) => ({ key: ++this.next, account: m.account, national: m.national })));
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  add(account: string): void {
    this.rows.update((r) => [...r, { key: ++this.next, account, national: '' }]);
  }

  remove(key: number): void {
    this.rows.update((r) => r.filter((x) => x.key !== key));
  }

  save(): void {
    const rows = this.rows().filter((r) => r.account || r.national);
    if (this.city().trim().length < 2) return this.problem.set('Give the city’s code on the platform.');
    if (rows.some((r) => !r.account || !r.national)) return this.problem.set('Each line needs an account and a national head.');
    if (new Set(rows.map((r) => r.account)).size !== rows.length) return this.problem.set('Two lines begin with the same account.');
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/national-setup', { cityCode: this.city().trim(), map: Object.fromEntries(rows.map((r) => [r.account, r.national])) }).subscribe({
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
