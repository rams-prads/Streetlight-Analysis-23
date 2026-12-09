import { Component, input, model } from '@angular/core';

/**
 * Toggle (spec section 5): a switch for a setting that takes effect at once. It is a button with role "switch"; navy
 * when on, and the state is also said in words beside it, so it never relies on colour alone.
 *
 *   <pj-toggle label="Send SMS reminders" [(checked)]="sms" />
 */
@Component({
  selector: 'pj-toggle',
  standalone: true,
  template: `
    <button type="button" class="pj-toggle" role="switch" [attr.aria-checked]="checked()" [disabled]="disabled()"
      (click)="checked.set(!checked())">
      <span class="pj-toggle-track" aria-hidden="true"><span class="pj-toggle-thumb"></span></span>
      <span>{{ label() }}</span>
      <span class="pj-toggle-state" aria-hidden="true">{{ checked() ? onText() : offText() }}</span>
    </button>
  `,
})
export class ToggleComponent {
  readonly label = input.required<string>();
  readonly checked = model<boolean>(false);
  readonly disabled = input<boolean>(false);
  readonly onText = input<string>('On');
  readonly offText = input<string>('Off');
}
