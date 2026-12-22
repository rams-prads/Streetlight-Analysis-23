import { Component, EventEmitter, HostListener, Input, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess, WaterCallType, WaterComplaint } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { currentPosition, errorText } from '../../water-utils';

/**
 * Log a complaint or a leak (WB-50). Its own dialog, apart from the register (AGENTS.md 3.2). It is given to the right
 * person automatically; problems show next to the field, never in a toast.
 */
@Component({
  selector: 'app-water-complaint-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-cmp-title">
      <div class="ptx-modal-head"><h2 id="wtr-cmp-title">Log a complaint</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          @if (note()) { <p class="ptx-alert warn" role="status">{{ note() }}</p> }
          <div class="wtr-form-grid">
            <pj-field label="What is it about?" [error]="err('cmp-type')">
              <select id="cmp-type" class="pj-input" name="callCode" [(ngModel)]="form.callCode">
                <option value="">Choose</option>
                @for (t of types(); track t.code) { <option [value]="t.code">{{ i18n.lang() === 'te' ? t.nameTe : t.nameEn }}</option> }
              </select>
            </pj-field>
            <pj-field label="How it came in">
              <select id="cmp-source" class="pj-input" name="source" [(ngModel)]="form.source">
                <option value="COUNTER">At the counter</option>
                <option value="CALL_CENTRE">By phone</option>
                <option value="WHATSAPP">On WhatsApp</option>
                <option value="FIELD">Seen in the field</option>
              </select>
            </pj-field>
            <pj-field label="Consumer number" hint="If it is about one connection" [optional]="true">
              <input id="cmp-consumer" class="pj-input" name="consumerNo" [(ngModel)]="form.consumerNo" autocomplete="off" />
            </pj-field>
            <pj-field [label]="i18n.t('ward')" [error]="err('cmp-ward')">
              <select id="cmp-ward" class="pj-input" name="wardId" [(ngModel)]="form.wardId">
                <option value="">Choose the ward</option>
                @for (w of access.wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
              </select>
            </pj-field>
            <pj-field label="Where exactly" hint="Address or a landmark" [optional]="true">
              <input id="cmp-address" class="pj-input" name="address" [(ngModel)]="form.address" />
            </pj-field>
            <pj-field label="Name of the person complaining" [optional]="true">
              <input id="cmp-name" class="pj-input" name="complainantName" [(ngModel)]="form.complainantName" autocomplete="off" />
            </pj-field>
            <pj-field label="Their mobile number" hint="Updates are sent here by SMS" [optional]="true" [error]="err('cmp-mobile')">
              <input id="cmp-mobile" class="pj-input short" name="complainantMobile" [(ngModel)]="form.complainantMobile" inputmode="numeric" maxlength="10" autocomplete="off" />
            </pj-field>
            <pj-field label="Photo" [hint]="form.photoRef ? 'Photo attached' : ''" [optional]="true">
              <input id="cmp-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="upload($event)" [disabled]="uploading()" />
            </pj-field>
            <pj-field label="Location" [hint]="form.latitude != null ? form.latitude + ', ' + form.longitude : ''" [optional]="true">
              <button id="cmp-gps" type="button" class="pj-btn pj-btn-secondary" (click)="locate()">Use this device's location</button>
            </pj-field>
          </div>
          <pj-field label="What is the problem?" [error]="err('cmp-description')">
            <textarea id="cmp-description" class="pj-input" rows="3" name="description" [(ngModel)]="form.description"></textarea>
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">
          {{ busy() ? 'Logging the complaint…' : 'Log the complaint' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterComplaintFormComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  /** The complaint once logged, or null when the dialog was closed without logging one. */
  @Output() closed = new EventEmitter<WaterComplaint | null>();
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);

  readonly types = signal<WaterCallType[]>([]);
  form: any = {};
  readonly errors = signal<PjFormError[]>([]);
  readonly note = signal('');
  readonly busy = signal(false);
  readonly uploading = signal(false);

  ngOnInit(): void {
    this.form = { callCode: '', source: 'COUNTER', consumerNo: '', wardId: this.access.wards.length === 1 ? this.access.wards[0].wardId : '',
      complainantName: '', complainantMobile: '', description: '', address: '', latitude: null, longitude: null, photoRef: '' };
    this.water.get<Page<WaterCallType>>('/call-types', { active: true, limit: 100 }).subscribe({
      next: (p) => this.types.set(p.items),
      error: (e) => this.errors.set([{ fieldId: 'cmp-type', text: `The list could not be loaded: ${errorText(e)}` }]),
    });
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
    if (!f.callCode) list.push({ fieldId: 'cmp-type', text: 'Choose what it is about' });
    if (!f.wardId && !f.consumerNo.trim()) list.push({ fieldId: 'cmp-ward', text: 'Choose the ward, or give the consumer number' });
    if (f.complainantMobile && !/^[6-9]\d{9}$/.test(`${f.complainantMobile}`.trim())) list.push({ fieldId: 'cmp-mobile', text: 'Enter a 10-digit mobile number, or leave it empty' });
    if (f.description.trim().length < 5) list.push({ fieldId: 'cmp-description', text: 'Say what the problem is, in a few words' });
    this.errors.set(list);
    if (list.length) return;
    const body = { ...f, consumerNo: f.consumerNo.trim() || null, wardId: f.wardId || null, complainantMobile: f.complainantMobile || null,
      complainantName: f.complainantName || null, address: f.address || null, photoRef: f.photoRef || null };
    this.busy.set(true);
    this.water.post<WaterComplaint>('/complaints', body).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.closed.emit(c);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'cmp-description', text: `The complaint was not logged: ${errorText(e)}` }]);
      },
    });
  }
}
