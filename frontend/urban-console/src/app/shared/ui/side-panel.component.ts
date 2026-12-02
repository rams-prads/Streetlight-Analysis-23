import { Component, ElementRef, effect, input, output, viewChild } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { NativeDialog } from './native-dialog';

/**
 * Side panel (spec section 5): opens from the right over a list, 400px wide (the full screen below 768px), with the title,
 * a status tag, the content (usually a summary list), and a footer holding one main action and links to the full record.
 * Esc, the close button or a click outside close it, and focus goes back to the row that opened it.
 *
 * It is controlled: show it with [open], and set that back to false on (closed).
 *
 *   <pj-side-panel [open]="!!picked()" [heading]="picked()?.address" (closed)="picked.set(null)">
 *     <pj-tag pjPanelTag tone="problem">Late</pj-tag>
 *     <pj-summary-list [rows]="rows()" />
 *     <div pjPanelFoot><button class="pj-btn pj-btn-main">Take payment</button></div>
 *   </pj-side-panel>
 */
@Component({
  selector: 'pj-side-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <dialog #dialog class="pj-panel" [attr.aria-labelledby]="titleId" (cancel)="$event.preventDefault(); closed.emit()"
      (click)="outside($event)">
      <div class="pj-panel-head">
        <div class="pj-panel-heading">
          <h2 #title class="pj-panel-title" [id]="titleId" tabindex="-1">{{ heading() }}</h2>
          <ng-content select="[pjPanelTag]"></ng-content>
        </div>
        <button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" (click)="closed.emit()" aria-label="Close" title="Close">
          <app-icon name="ri-close-line" [size]="24"></app-icon>
        </button>
      </div>
      <div class="pj-panel-body"><ng-content></ng-content></div>
      <div class="pj-panel-foot"><ng-content select="[pjPanelFoot]"></ng-content></div>
    </dialog>
  `,
})
export class SidePanelComponent {
  private static next = 0;
  readonly titleId = `pj-panel-title-${++SidePanelComponent.next}`;

  readonly open = input<boolean>(false);
  readonly heading = input<string | null | undefined>('');
  /** The person asked to close it (Esc, the close button, or a click outside). */
  readonly closed = output<void>();

  private dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  private native = new NativeDialog('closing');

  constructor() {
    effect(() => {
      const dialog = this.dialog().nativeElement;
      if (this.open()) this.native.open(dialog, this.title().nativeElement);
      else this.native.close(dialog);
    });
  }

  /** A click on the dialog element itself (not its content) landed on the backdrop. */
  outside(event: MouseEvent): void {
    if (event.target === this.dialog().nativeElement) this.closed.emit();
  }
}
