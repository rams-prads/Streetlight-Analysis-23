import { AfterViewInit, Component, Directive, ElementRef, HostListener, inject, input, output, signal, viewChild } from '@angular/core';
import { Observable } from 'rxjs';
import { PtxService } from '../../../core/services/ptx.service';
import { ErrorSummaryComponent, PjFormError } from '../../../shared/ui';
import { errorText } from '../ptx-utils';

/**
 * The frame of the Property Tax forms: the title, the list of problems, the fields (projected), and Save and Go back.
 * Escape and a click outside close it, unless it is saving.
 */
@Component({
  selector: 'app-ptx-dialog',
  standalone: true,
  imports: [ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" [attr.aria-labelledby]="id">
      <div class="ptx-modal-head"><h2 #title [id]="id" tabindex="-1" class="ptx-dialog-title">{{ heading() }}</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <ng-content></ng-content>
          <button type="submit" hidden></button>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        @if (saveText()) {
          <button type="button" class="pj-btn" [class.pj-btn-main]="!danger()" [class.pj-btn-danger-fill]="danger()" (click)="submit()"
            [disabled]="busy()" [attr.aria-busy]="busy()">{{ saveText() }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="cancel()" [disabled]="busy()">{{ backText() || (saveText() ? 'Go back' : 'Close') }}</button>
      </div>
    </section>
  `,
})
export class PtxDialogComponent implements AfterViewInit {
  private static next = 0;
  readonly id = `ptx-dialog-${++PtxDialogComponent.next}`;
  readonly heading = input.required<string>();
  /** The main button's words; empty when there is nothing left to save. */
  readonly saveText = input('Save');
  /** The other button's words, for a page that is not in English. */
  readonly backText = input('');
  readonly danger = input(false);
  readonly busy = input(false);
  readonly errors = input<PjFormError[]>([]);
  readonly save = output<void>();
  readonly closed = output<void>();
  private title = viewChild.required<ElementRef<HTMLElement>>('title');

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  /** Enter in a field and the main button do the same; neither sends twice. */
  submit(): void {
    if (!this.busy() && this.saveText()) this.save.emit();
  }

  @HostListener('document:keydown.escape')
  cancel(): void {
    if (!this.busy()) this.closed.emit();
  }
}

/** What every such form does: keeps its problems by field, sends once, and answers with what was saved (or null). */
@Directive()
export abstract class PtxForm<T = any> {
  protected readonly ptx = inject(PtxService);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  /** What was saved, or null when nothing was. */
  readonly closed = output<T | null>();

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  /** Shows the problems; true when there are none. `rules` are [is it wrong?, the field, what to do]. */
  protected fine(rules: [boolean, string, string][]): boolean {
    this.errors.set(rules.filter(([wrong]) => wrong).map(([, fieldId, text]) => ({ fieldId, text })));
    return !this.errors().length;
  }

  /** Sends it; a refusal is shown at the field given. */
  protected send(call: Observable<T>, fieldId: string): void {
    this.busy.set(true);
    call.subscribe({
      next: (r) => {
        this.busy.set(false);
        this.closed.emit(r);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId, text: `Not saved: ${errorText(e)}` }]);
      },
    });
  }
}
