import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlMyLicence } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { cleanGstin, errorText, gstinProblem } from '../../trl-utils';

/**
 * The GST number on one of the trader's licences: add it, change it or take it off. The number is the trader's own
 * declaration; it is checked for its shape, its check character and its state, and the licensing section sees it at once.
 */
@Component({
  selector: 'app-trl-gst',
  standalone: true,
  imports: [FormsModule, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="licence()?.gstin ? 'Change the GST number' : 'Add the GST number'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="trl-gst-form" (submit)="$event.preventDefault(); save()" novalidate>
        @if (licence(); as l) {
          <p>For <b>{{ l.name }}</b>, licence <span class="pj-mono">{{ l.licenceNo }}</span>. Give it if the business is registered for GST. The licensing
            section keeps it with the licence, and it goes on any GST invoice for your fees.</p>
        }
        @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="GST number" hint="15 characters, as printed on the GST certificate">
          <input class="pj-input" name="gstin" maxlength="20" autocomplete="off" spellcheck="false" [(ngModel)]="gstin" />
        </pj-field>
      </form>
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-gst-form" class="pj-btn pj-btn-main" [disabled]="busy()">{{ licence()?.gstin ? 'Save the number' : 'Add the number' }}</button>
        @if (licence()?.gstin) { <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="busy()" (click)="remove()">Take it off</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlGstComponent {
  readonly open = input(false);
  readonly licence = input<TrlMyLicence | null>(null);
  readonly closed = output<void>();
  readonly saved = output<string>();
  private trl = inject(TrlService);
  readonly busy = signal(false);
  readonly problem = signal('');
  gstin = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const l = this.licence();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.gstin = l?.gstin ?? '';
      });
    });
  }

  save(): void {
    const number = cleanGstin(this.gstin);
    if (!number) return this.problem.set('Give the GST number, or close this if the business is not registered.');
    const bad = gstinProblem(number);
    if (bad) return this.problem.set(bad);
    this.send(number);
  }

  remove(): void {
    this.send(null);
  }

  private send(gstin: string | null): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string }>(`/portal/licences/${this.licence()!.licenceNo}/gst`, { gstin }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r.message);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
