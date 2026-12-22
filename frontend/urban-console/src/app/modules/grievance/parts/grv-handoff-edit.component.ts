import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvHandoffModule, GrvHandoffRule, GrvHandoffRules, GrvKind } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** Who does the work on one kind of complaint: the department here, or another module, for the kind or for each sub-category (SRS GRV-FR-011). */
@Component({
  selector: 'app-grv-handoff-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <p class="ptx-muted">A complaint sent to another module is worked on there. Its progress shows here, and the citizen keeps this complaint’s number.</p>
      @for (r of rows; track r.sub) {
        <div class="grv-handrow">
          <pj-field [label]="r.name">
            <select class="pj-input" [(ngModel)]="r.moduleCode" (ngModelChange)="r.workCode = ''">
              <option value="">{{ r.sub ? 'The same as the kind' : 'The department, here' }}</option>
              @for (m of modules(); track m.code) { <option [value]="m.code">{{ m.name }}{{ m.on ? '' : ' (turned off in Rules)' }}</option> }
            </select>
          </pj-field>
          @if (r.moduleCode) {
            <pj-field label="What it is there">
              <select class="pj-input" [(ngModel)]="r.workCode"><option value="">Choose</option>@for (w of work()[r.moduleCode]; track w.code) { <option [value]="w.code">{{ w.nameEn }}</option> }</select>
            </pj-field>
          }
        </div>
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class GrvHandoffEditComponent implements OnInit {
  readonly kind = input.required<GrvKind>();
  readonly rules = input.required<GrvHandoffRule[]>();
  readonly modules = input.required<GrvHandoffModule[]>();
  readonly saved = output<GrvHandoffRules>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly work = computed(() => Object.fromEntries(this.modules().map((m) => [m.code, m.work])) as Record<string, GrvHandoffModule['work']>);
  readonly busy = signal(false);
  readonly error = signal('');
  rows: { sub: string; name: string; moduleCode: string; workCode: string }[] = [];

  ngOnInit(): void {
    const rule = (sub: string) => this.rules().find((r) => (r.subcategoryCode || '') === sub);
    this.rows = [{ sub: '', name: this.kind().nameEn }, ...this.kind().subcategories.map((s) => ({ sub: s.code, name: s.nameEn }))]
      .map((x) => ({ ...x, moduleCode: rule(x.sub)?.moduleCode || '', workCode: rule(x.sub)?.workCode || '' }));
  }

  save(): void {
    const on = this.rows.filter((r) => r.moduleCode);
    const bare = on.find((r) => !r.workCode);
    if (bare) return this.error.set(`Choose what “${bare.name}” is there.`);
    this.busy.set(true);
    this.error.set('');
    this.grv.put<GrvHandoffRules>(`/handoffs/rules/${this.kind().code}`, { rules: on.map((r) => ({ subcategoryCode: r.sub || null, moduleCode: r.moduleCode, workCode: r.workCode })) }).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
