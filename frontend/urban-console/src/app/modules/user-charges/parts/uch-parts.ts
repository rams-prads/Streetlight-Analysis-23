import { Component, OnDestroy, effect, inject, input, signal } from '@angular/core';
import { UchService } from '../../../core/services/uch.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';

/** A photo kept with a record. It is read with the person's own sign-in, so it cannot be opened by its address alone. */
@Component({
  selector: 'app-uch-photo',
  standalone: true,
  template: `
    @if (url(); as u) { <a class="uch-photo" [href]="u" target="_blank" rel="noopener"><img [src]="u" [alt]="alt()" /></a> }
    @else if (failed()) { <p class="pj-muted">The photo could not be opened.</p> }
    @else { <span class="uch-photo wait" aria-hidden="true"></span> }
  `,
})
export class UchPhotoComponent implements OnDestroy {
  readonly ref = input.required<string>();
  readonly alt = input('Photo');
  private api = inject(UchService);
  readonly url = signal('');
  readonly failed = signal(false);

  constructor() {
    effect((onCleanup) => {
      const sub = this.api.file(this.ref()).subscribe({
        next: (b) => { this.drop(); this.failed.set(false); this.url.set(URL.createObjectURL(b)); },
        error: () => this.failed.set(true),
      });
      onCleanup(() => sub.unsubscribe());
    });
  }

  private drop(): void {
    if (this.url()) URL.revokeObjectURL(this.url());
  }

  ngOnDestroy(): void {
    this.drop();
  }
}

/** Papers kept with a record; each opens in a new tab. */
@Component({
  selector: 'app-uch-papers',
  standalone: true,
  imports: [IconComponent],
  template: `
    <ul class="uch-papers">
      @for (p of papers(); track p.ref) { <li><button type="button" class="pj-link" (click)="open(p.ref)"><app-icon name="ri-attachment-2" [size]="16"></app-icon> {{ p.title }}</button></li> }
    </ul>
    @if (problem()) { <p class="pj-muted" role="alert">{{ problem() }}</p> }
  `,
})
export class UchPapersComponent {
  readonly papers = input.required<{ ref: string; title: string }[]>();
  private api = inject(UchService);
  readonly problem = signal('');

  open(ref: string): void {
    // opened before the answer comes, or the browser takes it for an advert
    const tab = window.open('', '_blank');
    this.problem.set('');
    this.api.file(ref).subscribe({
      next: (b) => {
        const url = URL.createObjectURL(b);
        if (tab) tab.location.href = url;
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      },
      error: () => { tab?.close(); this.problem.set('The paper could not be opened. Try again.'); },
    });
  }
}

/** What happened to a record, newest first. */
@Component({
  selector: 'app-uch-history',
  standalone: true,
  template: `<ol class="uch-history">@for (h of rows(); track $index) { <li><span>{{ h.text }}</span><small>{{ date(h.at, lang()) }}@if (h.actor) {, {{ h.actor }}}</small></li> }</ol>`,
})
export class UchHistoryComponent {
  readonly rows = input.required<{ text: string; at: string; actor?: string }[]>();
  readonly lang = input<'en' | 'te'>('en');
  readonly date = dateText;
}

/** What happened to a record whose page does not bring it along: asked for when the record is opened. */
@Component({
  selector: 'app-uch-story',
  standalone: true,
  imports: [UchHistoryComponent],
  template: `@if (rows().length) { <section class="uch-more"><h3>What happened</h3><app-uch-history [rows]="rows()" /></section> }`,
})
export class UchStoryComponent {
  readonly kind = input.required<string>();
  readonly no = input.required<string>();
  private api = inject(UchService);
  readonly rows = signal<{ text: string; at: string; actor?: string }[]>([]);

  constructor() {
    effect((onCleanup) => {
      const path = `/history/${this.kind()}`, no = this.no();
      const sub = this.api.get<{ items: { text: string; at: string; actor?: string }[] }>(path, { no }).subscribe({ next: (x) => this.rows.set(x.items), error: () => this.rows.set([]) });
      onCleanup(() => sub.unsubscribe());
    });
  }
}
