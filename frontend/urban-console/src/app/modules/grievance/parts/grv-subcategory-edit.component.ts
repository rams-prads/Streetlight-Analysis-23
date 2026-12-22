import { Component, OnChanges, SimpleChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvKind, GrvSubcategory } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { REQUEST_TYPES, limitText, requestTypeText, splitWords } from '../kind-utils';

/** One sub-category of a kind of complaint (SRS GRV-FR-009), or a new one. What is left empty follows the kind. */
@Component({
  selector: 'app-grv-subcategory-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <pj-field label="Name"><input class="pj-input" maxlength="120" [(ngModel)]="f.nameEn" autocomplete="off" /></pj-field>
      <pj-field label="Name in Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="160" [(ngModel)]="f.nameTe" autocomplete="off" /></pj-field>
      <pj-field label="Time limit, in hours" [optional]="true" [hint]="'Left empty: ' + limitText(kind().slaHours) + ', as for the kind'">
        <input class="pj-input short" type="number" min="1" max="2160" [(ngModel)]="f.slaHours" /></pj-field>
      <pj-field label="What sort of request it is">
        <select class="pj-input" [(ngModel)]="f.requestType">
          <option value="">As for the kind ({{ typeText(kind().requestType) }})</option>
          @for (r of types; track r.value) { <option [value]="r.value">{{ r.en }}</option> }
        </select>
      </pj-field>
      <pj-field label="Words that point to it" [optional]="true" hint="With commas between them"><textarea class="pj-input" rows="2" [(ngModel)]="f.keywords"></textarea></pj-field>
      @if (sub()) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In use. Complaints that already have it keep it</span></label> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ sub() ? 'Save' : 'Add it' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class GrvSubcategoryEditComponent implements OnChanges {
  readonly kind = input.required<GrvKind>();
  readonly sub = input<GrvSubcategory | null>(null);
  readonly saved = output<GrvKind>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly types = REQUEST_TYPES;
  readonly limitText = limitText;
  readonly typeText = requestTypeText;
  readonly busy = signal(false);
  readonly error = signal('');
  f: any = {};

  ngOnChanges(_: SimpleChanges): void {
    const s = this.sub();
    this.f = { nameEn: s?.nameEn || '', nameTe: s?.nameTe || '', slaHours: s?.slaHours ?? null, requestType: s?.requestType || '', keywords: (s?.keywords || []).join(', '), isActive: s?.isActive ?? true };
    this.error.set('');
  }

  save(): void {
    const f = this.f;
    if (f.nameEn.trim().length < 3) {
      this.error.set('Give it a name of 3 letters or more.');
      return;
    }
    const hours = f.slaHours === null || f.slaHours === '' ? null : Math.round(Number(f.slaHours));
    if (hours !== null && !(hours >= 1)) {
      this.error.set('The time limit has to be at least 1 hour, or left empty.');
      return;
    }
    const body = { nameEn: f.nameEn.trim(), nameTe: f.nameTe.trim() || null, slaHours: hours, requestType: f.requestType || null, keywords: splitWords(f.keywords), isActive: f.isActive };
    const path = `/taxonomy/${this.kind().code}/subcategories`;
    const s = this.sub();
    this.busy.set(true);
    this.error.set('');
    (s ? this.grv.put<GrvKind>(`${path}/${s.code}`, body) : this.grv.post<GrvKind>(path, body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
