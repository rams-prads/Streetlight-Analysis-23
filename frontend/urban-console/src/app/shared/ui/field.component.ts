import { AfterContentInit, Component, ElementRef, effect, inject, input, signal } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';

let nextId = 0;

type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

/**
 * Text field, select or text area (spec section 5): the label above, an optional hint under it, the error above the
 * control, then the control itself, projected in with class "pj-input". The field wires the control for screen readers:
 * it gives the control an id if it has none, points the label at it, and sets aria-describedby and aria-invalid.
 *
 *   <pj-field label="Mobile number" hint="We send the receipt here" [error]="mobileError()">
 *     <input class="pj-input" type="tel" autocomplete="tel" [(ngModel)]="mobile" />
 *   </pj-field>
 */
@Component({
  selector: 'pj-field',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-field', '[class.invalid]': '!!error()' },
  template: `
    <label class="pj-field-label" [attr.for]="controlId()">
      {{ label() }}@if (optional()) {<span class="pj-field-optional"> ({{ optionalText() }})</span>}
    </label>
    @if (hint()) { <span class="pj-field-hint" [id]="hintId">{{ hint() }}</span> }
    @if (error()) {
      <span class="pj-field-error" [id]="errorId">
        <app-icon name="ri-error-warning-line" [size]="20"></app-icon><span><span class="pj-sr-only">Error: </span>{{ error() }}</span>
      </span>
    }
    <ng-content></ng-content>
  `,
})
export class FieldComponent implements AfterContentInit {
  readonly label = input.required<string>();
  readonly hint = input<string>('');
  /** What is wrong and how to fix it ("Enter a 10-digit mobile number"); empty when the value is fine. */
  readonly error = input<string>('');
  /** Adds "(optional)" to the label. Fields are required unless marked. */
  readonly optional = input<boolean>(false);
  /** That word in the person's language. */
  readonly optionalText = input('optional');

  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  private control = signal<Control | null>(null);
  readonly controlId = signal('');
  private readonly uid = `pj-field-${++nextId}`;
  readonly hintId = `${this.uid}-hint`;
  readonly errorId = `${this.uid}-error`;

  constructor() {
    effect(() => {
      const el = this.control();
      if (!el) return;
      const ids = [this.error() ? this.errorId : '', this.hint() ? this.hintId : ''].filter(Boolean);
      if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
      else el.removeAttribute('aria-describedby');
      if (this.error()) el.setAttribute('aria-invalid', 'true');
      else el.removeAttribute('aria-invalid');
    });
  }

  ngAfterContentInit(): void {
    const el = this.host.nativeElement.querySelector<Control>('input, select, textarea');
    if (!el) return;
    if (!el.id) el.id = `${this.uid}-control`;
    this.controlId.set(el.id);
    this.control.set(el);
  }
}
