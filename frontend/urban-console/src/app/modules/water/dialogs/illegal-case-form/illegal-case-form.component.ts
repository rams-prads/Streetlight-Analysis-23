import { Component, EventEmitter, HostListener, Input, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { WaterIllegalCase } from '../illegal-case-panel/illegal-case-panel.component';
import { currentPosition, errorText } from '../../water-utils';

/**
 * Report a suspected illegal connection (WB-53). A photo taken on the spot and the location are required, so the field
 * team can find it. Its own dialog, apart from the register (AGENTS.md 3.2).
 */
@Component({
  selector: 'app-illegal-case-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-case-title">
      <div class="ptx-modal-head"><h2 id="wtr-case-title">Report a suspected illegal connection</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          @if (note()) { <p class="ptx-alert warn" role="status">{{ note() }}</p> }
          <div class="wtr-form-grid">
            <pj-field [label]="i18n.t('ward')" [optional]="true">
              <select id="case-ward" class="pj-input" name="wardId" [(ngModel)]="form.wardId">
                <option value="">Not sure</option>
                @for (w of access.wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
              </select>
            </pj-field>
            <pj-field [label]="i18n.t('address')" hint="Or the nearest landmark" [optional]="true">
              <input id="case-address" class="pj-input" name="address" [(ngModel)]="form.address" />
            </pj-field>
            <pj-field label="Photo taken on the spot" [hint]="form.photoRef ? 'Photo attached' : ''" [error]="err('case-photo')">
              <input id="case-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="upload($event)" [disabled]="uploading()" />
            </pj-field>
            <pj-field label="Location" [hint]="form.latitude != null ? form.latitude + ', ' + form.longitude : 'Stand at the spot and capture it'" [error]="err('case-gps')">
              <button id="case-gps" type="button" class="pj-btn pj-btn-secondary" (click)="locate()">Use this device's location</button>
            </pj-field>
          </div>
          <pj-field label="What was seen" [optional]="true">
            <textarea id="case-description" class="pj-input" rows="3" name="description" [(ngModel)]="form.description"></textarea>
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">
          {{ busy() ? 'Reporting…' : 'Report it' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class IllegalCaseFormComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  /** The case once reported, or null when the dialog was closed without reporting one. */
  @Output() closed = new EventEmitter<WaterIllegalCase | null>();
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);

  form: any = {};
  readonly errors = signal<PjFormError[]>([]);
  readonly note = signal('');
  readonly busy = signal(false);
  readonly uploading = signal(false);

  ngOnInit(): void {
    this.form = { source: 'STAFF', wardId: this.access.wards.length === 1 ? this.access.wards[0].wardId : '', address: '', description: '',
      latitude: null, longitude: null, photoRef: '' };
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  async locate(): Promise<void> {
    this.note.set('');
    try {
      const p = await currentPosition();
      this.form.latitude = p.lat;
      this.form.longitude = p.lng;
    } catch (e: any) {
      this.note.set(`The location could not be read: ${e?.message || 'the device did not give one'}.`);
    }
  }

  upload(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        this.form.photoRef = r.ref;
      },
      error: (e) => {
        this.uploading.set(false);
        this.note.set(`The photo was not uploaded: ${errorText(e)}`);
      },
    });
  }

  submit(): void {
    const f = this.form;
    const list: PjFormError[] = [];
    if (!f.photoRef) list.push({ fieldId: 'case-photo', text: 'Take a photo of the connection' });
    if (f.latitude == null) list.push({ fieldId: 'case-gps', text: 'Capture the location, standing at the spot' });
    this.errors.set(list);
    if (list.length) return;
    const body = { ...f, wardId: f.wardId || null, address: f.address || null, description: f.description || null };
    this.busy.set(true);
    this.water.post<WaterIllegalCase>('/illegal-cases', body).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.closed.emit(c);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'case-photo', text: `The case was not reported: ${errorText(e)}` }]);
      },
    });
  }
}
