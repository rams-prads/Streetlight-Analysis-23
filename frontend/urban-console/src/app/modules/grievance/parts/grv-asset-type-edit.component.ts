import { Component, OnChanges, SimpleChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAssetType, GrvDepartment } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** A sort of thing that carries a QR code (SRS GRV-FR-007), and what can be reported about it. */
@Component({
  selector: 'app-grv-asset-type-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <pj-field label="Name"><input class="pj-input" maxlength="120" [(ngModel)]="f.nameEn" autocomplete="off" /></pj-field>
      <pj-field label="Name in Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="160" [(ngModel)]="f.nameTe" autocomplete="off" /></pj-field>
      @if (!type()) { <pj-field label="Letters its codes start with" hint="2 to 4 letters, for example SL. They cannot be changed later"><input class="pj-input short pj-mono" maxlength="4" [(ngModel)]="f.prefix" autocomplete="off" /></pj-field> }
      <fieldset class="pj-choices">
        <legend>What can be reported about it</legend>
        @for (d of departments(); track d.code) {
          @for (c of d.categories; track c.code) {
            @if (c.isActive || f.codes.includes(c.code)) { <label class="pj-choice"><input type="checkbox" [checked]="f.codes.includes(c.code)" (change)="toggle(c.code)" /><span>{{ c.nameEn }}</span></label> }
          }
        }
      </fieldset>
      @if (type()) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In use: more of them can be added</span></label> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ type() ? 'Save' : 'Add it' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class GrvAssetTypeEditComponent implements OnChanges {
  readonly type = input<GrvAssetType | null>(null);
  readonly departments = input.required<GrvDepartment[]>();
  readonly saved = output<GrvAssetType>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly error = signal('');
  f: { nameEn: string; nameTe: string; prefix: string; codes: string[]; isActive: boolean } = { nameEn: '', nameTe: '', prefix: '', codes: [], isActive: true };

  ngOnChanges(c: SimpleChanges): void {
    const t = this.type();
    if (!c['type'] || !t) return;
    this.f = { nameEn: t.nameEn, nameTe: t.nameTe || '', prefix: t.prefix, codes: [...t.categoryCodes], isActive: t.isActive };
    this.error.set('');
  }

  toggle(code: string): void {
    this.f.codes = this.f.codes.includes(code) ? this.f.codes.filter((c) => c !== code) : [...this.f.codes, code];
  }

  save(): void {
    const f = this.f;
    const t = this.type();
    const missing = f.nameEn.trim().length < 3 ? 'Give it a name of 3 letters or more.' : !/^[A-Za-z]{2,4}$/.test(f.prefix.trim()) ? 'Give 2 to 4 letters for its codes.' : !f.codes.length ? 'Choose at least one kind of complaint.' : '';
    this.error.set(missing);
    if (missing) return;
    const body = { nameEn: f.nameEn.trim(), nameTe: f.nameTe.trim() || null, categoryCodes: f.codes, isActive: f.isActive };
    this.busy.set(true);
    (t ? this.grv.put<GrvAssetType>(`/assets/types/${t.code}`, body) : this.grv.post<GrvAssetType>('/assets/types', { ...body, prefix: f.prefix.trim() })).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
