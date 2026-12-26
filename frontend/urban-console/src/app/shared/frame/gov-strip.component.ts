import { Component, inject, input } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { FrameContextService } from './frame-context.service';

/**
 * The government strip (spec 4.1): whose service this is on the left; skip link, text size and language on the right.
 * The skip link is the first keyboard stop on every page. Phones show the city's short name, A+ and the language.
 */
@Component({
  selector: 'pj-gov-strip',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-strip no-print' },
  template: `
    <div class="pj-strip-where">
      @if (city()) {
        <span class="pj-strip-short">{{ city() }}</span><span class="pj-strip-gov">{{ city() }}</span>
      } @else if (ctx.isSuperAdmin()) {
        <span class="pj-strip-short">PUROJAS administration</span>
        <span class="pj-strip-gov">PUROJAS platform administration</span>
      } @else {
        <span class="pj-strip-short" [attr.title]="ctx.cityName()">{{ ctx.cityShort() }}</span>
        @if (ctx.stateName()) {
          <span class="pj-strip-gov">Government of {{ ctx.stateName() }}</span>
          @if (ctx.cityName()) { <span class="pj-strip-dot" aria-hidden="true">·</span> }
        }
        <span class="pj-strip-city">{{ ctx.cityName() }}</span>
      }
    </div>
    <div class="pj-strip-tools">
      <a class="pj-strip-btn pj-skip" href="#pj-content" (click)="skip($event)">Skip to content</a>
      <span class="pj-strip-sep pj-skip-sep" aria-hidden="true"></span>
      <div class="pj-strip-size" role="group" aria-label="Text size">
        <button type="button" class="pj-strip-btn pj-size-small" [attr.aria-pressed]="ctx.textSize() === 'small'"
          (click)="ctx.setTextSize('small')" aria-label="Smaller text" title="Smaller text">A−</button>
        <button type="button" class="pj-strip-btn pj-size-normal" [attr.aria-pressed]="ctx.textSize() === 'normal'"
          (click)="ctx.setTextSize('normal')" aria-label="Normal text" title="Normal text">A</button>
        <button type="button" class="pj-strip-btn pj-size-large" [attr.aria-pressed]="ctx.textSize() === 'large'"
          (click)="ctx.setTextSize(ctx.textSize() === 'large' && narrow() ? 'normal' : 'large')" aria-label="Larger text" title="Larger text">A+</button>
      </div>
      <span class="pj-strip-sep" aria-hidden="true"></span>
      <button type="button" class="pj-strip-btn" (click)="ctx.toggleLanguage()"
        [attr.aria-label]="ctx.language() === 'te' ? 'Switch to English' : 'తెలుగులోకి మార్చండి (Switch to Telugu)'"
        [attr.lang]="ctx.language() === 'te' ? 'en' : 'te'">
        <app-icon name="ri-translate-2" [size]="16"></app-icon>{{ ctx.language() === 'te' ? 'English' : 'తెలుగు' }}
      </button>
    </div>
  `,
})
export class GovStripComponent {
  ctx = inject(FrameContextService);
  /** The city a page open to anyone is about; otherwise it is the city the person signed in to. */
  readonly city = input('');

  /** On a phone A+ is the only size button, so pressing it again goes back to normal. */
  narrow(): boolean {
    return !window.matchMedia('(min-width: 768px)').matches;
  }

  /** Moves focus to the page itself, past the strip, the top bar and the menu. */
  skip(event: Event): void {
    event.preventDefault();
    const target = document.getElementById('pj-content');
    if (!target) return;
    if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
    target.focus();
    target.scrollIntoView({ block: 'start' });
  }
}
