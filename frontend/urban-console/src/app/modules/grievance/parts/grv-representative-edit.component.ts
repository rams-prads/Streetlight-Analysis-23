import { Component, OnChanges, SimpleChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvRepresentative, GrvWard } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { OFFICES } from '../referral-utils';

/** One public representative in the register (SRS GRV-FR-008), or a new one. */
@Component({
  selector: 'app-grv-representative-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <pj-field label="Name"><input class="pj-input" maxlength="120" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
      <pj-field label="Office">
        <select class="pj-input" [(ngModel)]="f.office">@for (o of offices; track o.code) { <option [value]="o.code">{{ o.text }}</option> }</select>
      </pj-field>
      @if (f.office === 'COUNCILLOR') {
        <pj-field label="Ward" [optional]="true">
          <select class="pj-input" [ngModel]="f.wardId" (ngModelChange)="ward($event)">
            <option value="">Not set</option>
            @for (w of wards(); track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
          </select>
        </pj-field>
      } @else {
        <pj-field label="Constituency" [optional]="true"><input class="pj-input" maxlength="120" [(ngModel)]="f.area" autocomplete="off" /></pj-field>
      }
      <pj-field label="Address for letters" [optional]="true"><textarea class="pj-input" rows="2" maxlength="500" [(ngModel)]="f.address"></textarea></pj-field>
      <pj-field label="Mobile number" [optional]="true"><input class="pj-input short" type="tel" inputmode="numeric" maxlength="10" [(ngModel)]="f.mobile" autocomplete="off" /></pj-field>
      <pj-field label="E-mail" [optional]="true"><input class="pj-input" type="email" maxlength="150" [(ngModel)]="f.email" autocomplete="off" /></pj-field>
      @if (person()) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In office. Without the tick they stay in the register, but are not offered for new complaints</span></label> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ person() ? 'Save' : 'Add to the register' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>`,
})
export class GrvRepresentativeEditComponent implements OnChanges {
  readonly person = input<GrvRepresentative | null>(null);
  readonly wards = input.required<GrvWard[]>();
  readonly saved = output<GrvRepresentative>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly offices = OFFICES;
  readonly busy = signal(false);
  readonly error = signal('');
  f = { name: '', office: 'COUNCILLOR', area: '', wardId: '', address: '', mobile: '', email: '', isActive: true };

  ngOnChanges(c: SimpleChanges): void {
    const p = this.person();
    if (!c['person'] || !p) return;
    this.f = { name: p.name, office: p.office, area: p.area || '', wardId: p.wardId || '', address: p.address || '', mobile: p.mobile || '', email: p.email || '', isActive: p.isActive };
    this.error.set('');
  }

  ward(id: string): void {
    this.f.wardId = id;
    const w = this.wards().find((x) => x.wardId === id);
    this.f.area = w ? `Ward ${w.wardNumber}` : '';
  }

  save(): void {
    const f = this.f;
    const missing = f.name.trim().length < 3 ? 'Give their name.' : f.mobile.trim() && !/^[6-9]\d{9}$/.test(f.mobile.trim()) ? 'Enter a 10-digit mobile number that starts with 6, 7, 8 or 9.' : '';
    this.error.set(missing);
    if (missing) return;
    const t = (v: string) => v.trim() || null;
    const body = { name: f.name.trim(), office: f.office, area: t(f.area), wardId: f.office === 'COUNCILLOR' ? f.wardId || null : null, address: t(f.address), mobile: t(f.mobile), email: t(f.email), isActive: f.isActive };
    const p = this.person();
    this.busy.set(true);
    (p ? this.grv.put<GrvRepresentative>(`/referrals/representatives/${p.id}`, body) : this.grv.post<GrvRepresentative>('/referrals/representatives', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
