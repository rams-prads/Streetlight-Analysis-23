import { Component, computed, inject, input, model, signal } from '@angular/core';
import { WaterService } from '../../../core/services/water.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent } from '../../../shared/ui';
import { metresBetween } from '../call-utils';
import { compressPhoto, currentPosition, dataUrlToBlob, errorText } from '../water-utils';

export interface WaterProof { photoRef: string; latitude: number | null; longitude: number | null }
export const NO_PROOF: WaterProof = { photoRef: '', latitude: null, longitude: null };

/** Proof from the field: a photo, and where this phone is, with how far that is from the place. */
@Component({
  selector: 'app-water-proof',
  standalone: true,
  imports: [FieldComponent, IconComponent],
  template: `
    <pj-field [label]="photoLabel()" [optional]="!photoNeeded()" [hint]="uploading() ? 'Adding the photo…' : value().photoRef ? 'Photo added' : ''" [error]="photoError()">
      <input class="pj-input" [id]="fieldId() + '-photo'" type="file" accept="image/*" capture="environment" (change)="attach($event)" />
    </pj-field>
    <div class="wtr-proof-place" [id]="fieldId() + '-place'" tabindex="-1">
      <button type="button" class="pj-btn pj-btn-secondary" (click)="locate()" [disabled]="locating()" [attr.aria-busy]="locating()"><app-icon name="ri-map-pin-line" [size]="18"></app-icon> {{ value().latitude == null ? 'Add this phone’s location' : 'Update the location' }}</button>
      <span role="status">{{ placeText() }}</span>
      @if (placeError()) { <p class="wtr-error" role="alert">{{ placeError() }}</p> }
    </div>
  `,
})
export class WaterProofComponent {
  readonly value = model<WaterProof>({ ...NO_PROOF });
  readonly fieldId = input('proof');
  readonly photoLabel = input('Photo');
  readonly photoNeeded = input(true);
  readonly photoMissing = input('');
  readonly placeMissing = input('');
  /** The place the person should be at, when it is known. */
  readonly lat = input<number | null>(null);
  readonly lng = input<number | null>(null);
  readonly placeName = input('the address');
  private water = inject(WaterService);
  readonly uploading = signal(false);
  readonly locating = signal(false);
  private readonly failedPhoto = signal('');
  private readonly failedPlace = signal('');
  readonly photoError = computed(() => this.failedPhoto() || (this.value().photoRef ? '' : this.photoMissing()));
  readonly placeError = computed(() => this.failedPlace() || (this.value().latitude != null ? '' : this.placeMissing()));
  readonly placeText = computed(() => {
    const v = this.value();
    if (v.latitude == null || v.longitude == null) return '';
    const lat = this.lat();
    const lng = this.lng();
    if (lat == null || lng == null) return 'Location added';
    const m = metresBetween(v.latitude, v.longitude, lat, lng);
    return `${m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`} from ${this.placeName()}`;
  });

  async attach(ev: Event): Promise<void> {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.failedPhoto.set('');
    const failed = (text: string) => { this.uploading.set(false); el.value = ''; this.failedPhoto.set(`The photo was not added: ${text}`); };
    try {
      this.water.upload(dataUrlToBlob(await compressPhoto(file)), 'photo.jpg').subscribe({
        next: (r) => { this.value.update((v) => ({ ...v, photoRef: r.ref })); this.uploading.set(false); }, error: (e) => failed(errorText(e)),
      });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  async locate(): Promise<void> {
    this.locating.set(true);
    this.failedPlace.set('');
    try {
      const p = await currentPosition();
      this.value.update((v) => ({ ...v, latitude: p.lat, longitude: p.lng }));
    } catch (e: any) {
      this.failedPlace.set(e?.message || 'The location could not be read.');
    }
    this.locating.set(false);
  }
}
