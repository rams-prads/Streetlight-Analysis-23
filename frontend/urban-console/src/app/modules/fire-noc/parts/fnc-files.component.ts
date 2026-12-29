import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { FncService } from '../../../core/services/fnc.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';

/** Photos and papers kept with a record. A photo is shown; a PDF is a button. Both are fetched with the sign-in and open in a tab of their own. */
@Component({
  selector: 'app-fnc-file',
  standalone: true,
  imports: [IconComponent],
  template: `
    @if (failed()) { <span class="ptx-muted">{{ name() }} could not be opened.</span> }
    @else if (url()) {
      <a [href]="url()" target="_blank" rel="noopener" [class.paper]="!photo()">@if (photo()) { <img [src]="url()" [alt]="name()" /> } @else { <app-icon name="ri-file-text-line" [size]="20"></app-icon> {{ name() }} }<span class="pj-sr-only"> (opens in a new tab)</span></a>
    } @else { <span class="wait" aria-hidden="true"></span> }
  `,
  styles: `
    a { display: block; border-radius: var(--pj-radius-sm); }
    a:focus-visible { outline: var(--pj-focus-ring); outline-offset: 2px; }
    img, .wait { display: block; width: 112px; height: 84px; object-fit: cover; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); background: var(--pj-canvas); }
    a.paper { display: inline-flex; align-items: center; gap: var(--pj-space-2); min-height: var(--pj-touch-min); padding: 0 var(--pj-space-3); border: 1px solid var(--pj-line); color: var(--pj-blue); }
  `,
})
export class FncFileComponent {
  readonly ref = input.required<string>();
  readonly name = input('Photo');
  private fnc = inject(FncService);
  readonly url = signal('');
  readonly photo = signal(true);
  readonly failed = signal(false);

  constructor() {
    // reads only ref: reading url here as well would fetch the file again every time it arrived, without end
    effect((onCleanup) => {
      let copy = '';
      this.url.set('');
      this.failed.set(false);
      const sub = this.fnc.file(this.ref()).subscribe({ next: (b) => { this.photo.set(b.type.startsWith('image/')); this.url.set((copy = URL.createObjectURL(b))); }, error: () => this.failed.set(true) });
      onCleanup(() => { sub.unsubscribe(); if (copy) URL.revokeObjectURL(copy); });
    });
  }
}

/** A row of them. */
@Component({
  selector: 'app-fnc-files',
  standalone: true,
  imports: [FncFileComponent],
  template: `@if (files().length) { <div>@for (f of files(); track f) { <app-fnc-file [ref]="f" [name]="files().length > 1 ? what() + ' ' + ($index + 1) : what()" /> }</div> }`,
  styles: `div { display: flex; flex-wrap: wrap; gap: var(--pj-space-2); margin-top: var(--pj-space-2); }`,
})
export class FncFilesComponent {
  readonly refs = input.required<(string | null | undefined)[]>();
  readonly what = input('Photo');
  readonly files = computed(() => this.refs().filter((r): r is string => !!r));
}
