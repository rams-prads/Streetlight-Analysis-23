import { Component, EventEmitter, HostListener, Input, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterOrder } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { currentPosition, errorText } from '../../water-utils';

/**
 * Field proof that a disconnection or reconnection was carried out (WB-44, WB-45): a photo and the location are required,
 * the time is taken from the device. Its own dialog, apart from the order list (AGENTS.md 3.2).
 */
@Component({
  selector: 'app-water-order-proof-dialog',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-proof-title">
      <div class="ptx-modal-head">
        <h2 id="wtr-proof-title">{{ order.orderType === 'DISCONNECTION' ? 'Record the disconnection' : 'Record the reconnection' }}</h2>
      </div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <p class="ptx-muted">{{ order.consumerName }}, <span class="pj-mono">{{ order.consumerNo }}</span>@if (order.address) {, {{ order.address }} }</p>
          <pj-field label="Photo taken on the spot" [hint]="photoRef ? 'Photo attached' : ''" [error]="err('proof-photo')">
            <input id="proof-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="upload($event)" [disabled]="uploading()" />
          </pj-field>
          <pj-field label="Location" [hint]="latitude != null ? latitude + ', ' + longitude : 'Stand at the connection and capture it'" [error]="err('proof-gps')">
            <button id="proof-gps" type="button" class="pj-btn pj-btn-secondary" (click)="locate()">Use this device's location</button>
          </pj-field>
          <pj-field label="Note" [optional]="true">
            <textarea id="proof-remark" class="pj-input" rows="2" name="remark" [(ngModel)]="remark"></textarea>
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">{{ busy() ? 'Saving…' : 'Save the proof' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterOrderProofDialogComponent {
  @Input({ required: true }) order!: WaterOrder;
  /** The outcome to show on the page once saved, or null when closed without saving. */
  @Output() closed = new EventEmitter<string | null>();
  private water = inject(WaterService);

  photoRef = '';
  latitude: number | null = null;
  longitude: number | null = null;
  remark = '';
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly uploading = signal(false);

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  async locate(): Promise<void> {
    try {
      const p = await currentPosition();
      this.latitude = p.lat;
      this.longitude = p.lng;
      this.errors.update((l) => l.filter((e) => e.fieldId !== 'proof-gps'));
    } catch (e: any) {
      this.errors.set([{ fieldId: 'proof-gps', text: `The location could not be read: ${e?.message || 'the device did not give one'}` }]);
    }
  }

  upload(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        this.photoRef = r.ref;
      },
      error: (e) => {
        this.uploading.set(false);
        this.errors.set([{ fieldId: 'proof-photo', text: `The photo was not uploaded: ${errorText(e)}` }]);
      },
    });
  }

  submit(): void {
    const list: PjFormError[] = [];
    if (!this.photoRef) list.push({ fieldId: 'proof-photo', text: 'Take a photo of the connection' });
    if (this.latitude == null) list.push({ fieldId: 'proof-gps', text: 'Capture the location at the connection' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.water.post<any>(`/orders/${encodeURIComponent(this.order.orderNo)}/execute`, { photoRef: this.photoRef, latitude: this.latitude,
      longitude: this.longitude, remark: this.remark.trim() || null, executedAt: new Date().toISOString() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        const now = r.connectionStatus === 'ACTIVE' ? 'supplied again' : r.connectionStatus === 'DISCONNECTED' ? 'disconnected' : (r.connectionStatus || '').toLowerCase();
        this.closed.emit(`The proof for ${this.order.orderNo} is saved. Connection ${this.order.consumerNo} is now ${now}.`);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'proof-photo', text: `The proof was not saved: ${errorText(e)}` }]);
      },
    });
  }
}
