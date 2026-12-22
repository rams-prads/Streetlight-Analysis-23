import { Component, OnChanges, SimpleChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAsset, GrvAssetType, GrvWard } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, MiniMapComponent } from '../../../shared/ui';
import { currentPosition, grvErrorText } from '../grv-utils';

/** One thing with a QR code (SRS GRV-FR-007), or a new one: what it is, and exactly where it stands. */
@Component({
  selector: 'app-grv-asset-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent, IconComponent, MiniMapComponent],
  template: `
    <div class="grv-form">
      @if (!asset()) {
        <pj-field label="What it is">
          <select class="pj-input" [(ngModel)]="f.typeCode">
            <option value="">Choose one</option>
            @for (t of types(); track t.code) { @if (t.isActive) { <option [value]="t.code">{{ t.nameEn }}</option> } }
          </select>
        </pj-field>
      }
      <pj-field label="Name" hint="As people nearby would know it, for example “Pole by the temple”"><input class="pj-input" maxlength="150" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
      <pj-field label="Address or street" [optional]="true"><input class="pj-input" maxlength="500" [(ngModel)]="f.address" autocomplete="off" /></pj-field>
      <pj-field label="Where it stands" [hint]="f.latitude != null ? 'Marked' : 'Click the map, or use this device’s location if you are beside it'">
        <pj-mini-map #map [lat]="asset()?.latitude ?? null" [lng]="asset()?.longitude ?? null" [picking]="true" label="Map of where it stands" pickHint="Click the map where it stands."
          (picked)="mark($event.lat, $event.lng)" />
      </pj-field>
      <button type="button" class="pj-btn pj-btn-secondary grv-fit" (click)="locate(map)" [disabled]="locating()"><app-icon name="ri-map-pin-line" [size]="18"></app-icon> {{ locating() ? 'Finding you…' : 'Use this device’s location' }}</button>
      <pj-field label="Ward" [optional]="f.latitude != null">
        <select class="pj-input" [(ngModel)]="f.wardId">
          <option value="">{{ f.latitude != null ? 'From the place on the map' : 'Choose the ward' }}</option>
          @for (w of wards(); track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
        </select>
      </pj-field>
      @if (asset()) { <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In use. Take the tick off when it is removed: its label then stops working</span></label> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ asset() ? 'Save' : 'Add it' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class GrvAssetEditComponent implements OnChanges {
  readonly asset = input<GrvAsset | null>(null);
  readonly types = input.required<GrvAssetType[]>();
  readonly wards = input.required<GrvWard[]>();
  readonly saved = output<GrvAsset>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly locating = signal(false);
  readonly error = signal('');
  f: any = { typeCode: '', name: '', address: '', latitude: null, longitude: null, wardId: '', isActive: true };

  ngOnChanges(c: SimpleChanges): void {
    const a = this.asset();
    if (!c['asset'] || !a) return;
    this.f = { typeCode: a.typeCode, name: a.name, address: a.address || '', latitude: a.latitude, longitude: a.longitude, wardId: a.wardId, isActive: a.isActive };
    this.error.set('');
  }

  /** A new place decides the ward again. */
  mark(lat: number, lng: number): void {
    this.f.latitude = Math.round(lat * 1e6) / 1e6;
    this.f.longitude = Math.round(lng * 1e6) / 1e6;
    this.f.wardId = '';
  }

  async locate(map: MiniMapComponent): Promise<void> {
    this.locating.set(true);
    try {
      const p = await currentPosition();
      this.mark(p.lat, p.lng);
      map.placeDraft(p.lng, p.lat);
    } catch (e: any) {
      this.error.set(e?.message || 'The location could not be read.');
    } finally {
      this.locating.set(false);
    }
  }

  save(): void {
    const f = this.f;
    const a = this.asset();
    const missing = !f.typeCode ? 'Choose what it is.' : f.name.trim().length < 3 ? 'Give it a name of 3 letters or more.' : f.latitude == null && !f.wardId ? 'Mark the place on the map, or choose the ward.' : '';
    this.error.set(missing);
    if (missing) return;
    const body = { typeCode: f.typeCode, name: f.name.trim(), address: f.address.trim() || null, latitude: f.latitude, longitude: f.longitude, wardId: f.wardId || null, isActive: f.isActive };
    this.busy.set(true);
    (a ? this.grv.put<GrvAsset>(`/assets/${a.id}`, body) : this.grv.post<GrvAsset>('/assets', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
