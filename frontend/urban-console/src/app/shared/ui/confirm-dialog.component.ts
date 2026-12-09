import { Component, ElementRef, effect, input, output, viewChild } from '@angular/core';
import { NativeDialog } from './native-dialog';

/**
 * Dialog (spec section 5): only to confirm something that cannot be undone. It says what will happen and what it affects
 * (the projected content), and the safe choice has focus, so Enter or Esc never does the harmful thing by accident. A
 * click outside does not close it.
 *
 *   <pj-confirm-dialog [open]="asking()" heading="Cancel this bill?" confirmLabel="Cancel the bill" cancelLabel="Keep the bill"
 *     [destructive]="true" (confirm)="cancelBill()" (cancel)="asking.set(false)">
 *     The bill for December 2026 (₹1,240.00) will be removed from this property. This cannot be undone.
 *   </pj-confirm-dialog>
 */
@Component({
  selector: 'pj-confirm-dialog',
  standalone: true,
  template: `
    <dialog #dialog class="pj-dialog" role="alertdialog" [attr.aria-labelledby]="titleId" [attr.aria-describedby]="textId"
      (cancel)="$event.preventDefault(); cancel.emit()">
      <div class="pj-dialog-body">
        <h2 class="pj-dialog-title" [id]="titleId">{{ heading() }}</h2>
        <p class="pj-dialog-text" [id]="textId"><ng-content></ng-content></p>
      </div>
      <div class="pj-dialog-actions">
        <button #safe type="button" class="pj-btn pj-btn-secondary" (click)="cancel.emit()">{{ cancelLabel() }}</button>
        <button type="button" class="pj-btn" [class.pj-btn-danger-fill]="destructive()" [class.pj-btn-main]="!destructive()"
          (click)="confirm.emit()">{{ confirmLabel() }}</button>
      </div>
    </dialog>
  `,
})
export class ConfirmDialogComponent {
  private static next = 0;
  private readonly uid = ++ConfirmDialogComponent.next;
  readonly titleId = `pj-dialog-title-${this.uid}`;
  readonly textId = `pj-dialog-text-${this.uid}`;

  readonly open = input<boolean>(false);
  readonly heading = input.required<string>();
  /** Starts with a verb and names the action: "Cancel the bill", never "OK". */
  readonly confirmLabel = input.required<string>();
  /** The safe choice: "Keep the bill", "Go back". */
  readonly cancelLabel = input<string>('Go back');
  readonly destructive = input<boolean>(true);

  readonly confirm = output<void>();
  readonly cancel = output<void>();

  private dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  private safe = viewChild.required<ElementRef<HTMLButtonElement>>('safe');
  private native = new NativeDialog();

  constructor() {
    effect(() => {
      const dialog = this.dialog().nativeElement;
      if (this.open()) this.native.open(dialog, this.safe().nativeElement);
      else this.native.close(dialog);
    });
  }
}
