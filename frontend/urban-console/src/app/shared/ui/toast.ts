import { Component, Injectable, inject, signal } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';

export interface PjToast {
  id: number;
  text: string;
  undo?: () => void;
}

/** How long a toast stays: 5 seconds (spec section 5). */
export const PJ_TOAST_MS = 5000;

/**
 * Toasts (spec section 5): a short navy note at the bottom of the screen for 5 seconds, with an optional Undo, for small
 * saves only ("Note saved"). Never for money or errors: those stay on the page. One at a time; a new one replaces the last.
 *
 *   inject(PjToastService).show('Reminder sent to 12 owners', { undo: () => this.recall() });
 */
@Injectable({ providedIn: 'root' })
export class PjToastService {
  readonly current = signal<PjToast | null>(null);
  private next = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private paused = false;

  show(text: string, options: { undo?: () => void } = {}): void {
    clearTimeout(this.timer);
    this.paused = false;
    this.current.set({ id: ++this.next, text, undo: options.undo });
    this.arm();
  }

  dismiss(): void {
    clearTimeout(this.timer);
    this.paused = false;
    this.current.set(null);
  }

  undo(): void {
    const toast = this.current();
    this.dismiss();
    toast?.undo?.();
  }

  /** The person is reading or using it (pointer over it, or focus in it): keep it until they leave. */
  hold(on: boolean): void {
    this.paused = on;
    clearTimeout(this.timer);
    if (!on && this.current()) this.arm();
  }

  private arm(): void {
    this.timer = setTimeout(() => this.current.set(null), PJ_TOAST_MS);
  }
}

/** Where toasts appear. Placed once in app.html; the live region is always there so every toast is announced. */
@Component({
  selector: 'pj-toast-host',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-toast-host no-print' },
  template: `
    <div role="status" aria-live="polite" aria-atomic="true">
      @if (toasts.current(); as toast) {
        <div class="pj-toast" (mouseenter)="toasts.hold(true)" (mouseleave)="toasts.hold(false)"
          (focusin)="toasts.hold(true)" (focusout)="toasts.hold(false)">
          <span class="pj-toast-text">{{ toast.text }}</span>
          @if (toast.undo) { <button type="button" class="pj-toast-btn" (click)="toasts.undo()">Undo</button> }
          <button type="button" class="pj-toast-btn" (click)="toasts.dismiss()" aria-label="Close this message" title="Close">
            <app-icon name="ri-close-line" [size]="20"></app-icon>
          </button>
        </div>
      }
    </div>
  `,
})
export class ToastHostComponent {
  readonly toasts = inject(PjToastService);
}
