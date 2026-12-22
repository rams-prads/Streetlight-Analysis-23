import { Component, effect, inject, input, signal } from '@angular/core';
import { GrvService } from '../../../core/services/grv.service';

/** A stored photo. It is fetched with the sign-in, since an <img src> cannot send it, and shown from a local copy. */
@Component({
  selector: 'app-grv-photo',
  standalone: true,
  template: `
    @if (url()) {
      <a class="grv-photo" [href]="url()" target="_blank" rel="noopener"><img [src]="url()" [alt]="alt()" /></a>
    } @else if (failed()) {
      <p class="ptx-muted">The photo could not be loaded.</p>
    } @else {
      <div class="grv-photo grv-photo-wait" aria-hidden="true"></div>
    }
  `,
})
export class GrvPhotoComponent {
  readonly ref = input.required<string>();
  readonly alt = input<string>('Photo');
  private grv = inject(GrvService);
  readonly url = signal('');
  readonly failed = signal(false);

  constructor() {
    // Reads only ref: reading url here as well would fetch the photo again every time it arrived, without end.
    effect((onCleanup) => {
      const ref = this.ref();
      let copy = '';
      this.url.set('');
      this.failed.set(false);
      if (!ref) return;
      const request = this.grv.photo(ref).subscribe({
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
