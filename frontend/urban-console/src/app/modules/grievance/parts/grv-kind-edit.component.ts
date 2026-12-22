import { Component, OnChanges, SimpleChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvDepartment, GrvKind, GrvModule } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { REQUEST_TYPES, splitWords } from '../kind-utils';

/** The rules of one kind of complaint (SRS GRV-FR-009), or a new kind when none is given. */
@Component({
  selector: 'app-grv-kind-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      @if (!kind()) {
        <pj-field label="Name"><input class="pj-input" maxlength="120" [(ngModel)]="f.nameEn" autocomplete="off" /></pj-field>
        <pj-field label="Name in Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="160" [(ngModel)]="f.nameTe" autocomplete="off" /></pj-field>
        <pj-field label="Department that takes it">
          <select class="pj-input" [(ngModel)]="f.departmentCode">
            <option value="">Choose a department</option>
            @for (d of departments(); track d.code) { @if (d.isActive) { <option [value]="d.code">{{ d.nameEn }}</option> } }
          </select>
        </pj-field>
      }
      <pj-field label="What sort of request it is">
        <select class="pj-input" [(ngModel)]="f.requestType">@for (r of types; track r.value) { <option [value]="r.value">{{ r.en }}</option> }</select>
      </pj-field>
      <pj-field label="Time limit, in hours" hint="24 hours is a day, 168 a week"><input class="pj-input short" type="number" min="1" max="2160" [(ngModel)]="f.slaHours" /></pj-field>
      <pj-field label="Usual priority">
        <select class="pj-input short" [(ngModel)]="f.defaultPriority"><option value="NORMAL">Normal</option><option value="HIGH">High</option><option value="URGENT">Urgent</option></select>
      </pj-field>
      <pj-field label="Module that owns the work" [optional]="true" hint="For reports. To send complaints there, use “Change who does it”">
        <select class="pj-input" [(ngModel)]="f.moduleCode">
          <option value="">None: handled here</option>
          @for (m of modules(); track m.code) { <option [value]="m.code">{{ m.name }}</option> }
        </select>
      </pj-field>
      <fieldset class="pj-choices">
        <legend>Proof that it is done</legend>
        <label class="pj-choice"><input type="radio" name="grv-kind-proof" [value]="true" [(ngModel)]="f.onSite" /><span>Photos before and after, taken at the place</span></label>
        <label class="pj-choice"><input type="radio" name="grv-kind-proof" [value]="false" [(ngModel)]="f.onSite" /><span>A photo or scan of the result</span></label>
      </fieldset>
      <pj-field label="Moves up to, in order" [optional]="true" hint="Sign-in names with commas between them. Left empty, the department’s own chain is used">
        <textarea class="pj-input" rows="2" [(ngModel)]="f.escalation" autocomplete="off"></textarea>
      </pj-field>
      <pj-field label="Words that point to it" [optional]="true" hint="With commas between them. Used when the citizen does not choose a kind">
        <textarea class="pj-input" rows="2" [(ngModel)]="f.keywords"></textarea>
      </pj-field>
      @if (kind()) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In use: citizens and staff can choose it</span></label> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ kind() ? 'Save' : 'Add the kind' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class GrvKindEditComponent implements OnChanges {
  readonly kind = input<GrvKind | null>(null);
  readonly departments = input.required<GrvDepartment[]>();
  readonly modules = input.required<GrvModule[]>();
  readonly saved = output<GrvKind>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly types = REQUEST_TYPES;
  readonly busy = signal(false);
  readonly error = signal('');
  f: any = this.start(null);

  ngOnChanges(c: SimpleChanges): void {
    if (c['kind']) {
      this.f = this.start(this.kind());
      this.error.set('');
    }
  }

  private start(k: GrvKind | null): any {
    return {
      nameEn: '', nameTe: '', departmentCode: '', requestType: k?.requestType || 'COMPLAINT', slaHours: k?.slaHours ?? 72,
      defaultPriority: k?.defaultPriority || 'NORMAL', moduleCode: k?.moduleCode || '', onSite: k?.onSite ?? true,
      escalation: (k?.escalation || []).join(', '), keywords: (k?.keywords || []).join(', '), isActive: k?.isActive ?? true,
    };
  }

  save(): void {
    const f = this.f;
    const k = this.kind();
    if (!k && (f.nameEn.trim().length < 3 || !f.departmentCode)) {
      this.error.set('Give it a name of 3 letters or more, and choose the department.');
      return;
    }
    if (!(Number(f.slaHours) >= 1)) {
      this.error.set('The time limit has to be at least 1 hour.');
      return;
    }
    const body = {
      requestType: f.requestType, slaHours: Math.round(Number(f.slaHours)), defaultPriority: f.defaultPriority, moduleCode: f.moduleCode || null,
      onSite: f.onSite, escalation: splitWords(f.escalation), keywords: splitWords(f.keywords), isActive: f.isActive,
      ...(k ? {} : { nameEn: f.nameEn.trim(), nameTe: f.nameTe.trim() || null, departmentCode: f.departmentCode }),
    };
    this.busy.set(true);
    this.error.set('');
    (k ? this.grv.put<GrvKind>(`/taxonomy/${k.code}`, body) : this.grv.post<GrvKind>('/taxonomy', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
