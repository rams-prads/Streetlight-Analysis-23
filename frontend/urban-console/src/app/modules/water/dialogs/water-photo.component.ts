import { Component, effect, inject, input, signal } from '@angular/core';
import { WaterService } from '../../../core/services/water.service';

/** A photo kept by Water. It is fetched with the sign-in, since an <img src> cannot send it, and shown from a local copy. */
@Component({
  selector: 'app-water-photo',
  standalone: true,
  template: `
    @if (url()) { <a [href]="url()" target="_blank" rel="noopener"><img [src]="url()" [alt]="alt()" /></a> }
    @else if (failed()) { <p class="ptx-muted">The photo could not be loaded.</p> }
    @else { <div class="wtr-photo-wait" aria-hidden="true"></div> }
  `,
})
export class WaterPhotoComponent {
  readonly ref = input.required<string>();
  readonly alt = input<string>('Photo');
  private water = inject(WaterService);
  readonly url = signal('');
  readonly failed = signal(false);

  constructor() {
    // Reads only ref: reading url here as well would fetch the photo again every time it arrived, without end.
    effect((onCleanup) => {
      const ref = this.ref();
      let copy = '';
      this.url.set('');
      this.failed.set(false);
      const request = this.water.getBlob(`/uploads/${encodeURIComponent(ref)}`).subscribe({
        next: (b) => this.url.set((copy = URL.createObjectURL(b))),
        error: () => this.failed.set(true),
      });
      onCleanup(() => {
        request.unsubscribe();
        if (copy) URL.revokeObjectURL(copy);
      });
    });
  }
}
