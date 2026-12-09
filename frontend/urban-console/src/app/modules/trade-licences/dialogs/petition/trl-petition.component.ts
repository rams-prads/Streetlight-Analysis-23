import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlMyLicence } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** A revision petition against the late fee paid this year (TRL-T15). The Commissioner decides; any refund is paid back. */
@Component({
  selector: 'app-trl-petition',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Ask for the late fee back" (closed)="closed.emit()">
      @if (done(); as d) {
        <pj-confirmation heading="Petition filed" refLabel="Case" [reference]="d.caseNo"><p>{{ d.message }}</p></pj-confirmation>
      } @else if (licence(); as l) {
        <form class="pj-form-stack" id="trl-petition-form" (submit)="$event.preventDefault(); send()" novalidate>
          <p>{{ l.name }} paid a late fee of {{ money(l.lateFee) }} for {{ l.yearLabel }}. If the delay was not yours, the Commissioner can reduce or waive it.</p>
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          <pj-field label="Why the renewal was late" hint="Name any office that held it up, and the dates if you have them">
            <textarea class="pj-input" name="text" rows="4" maxlength="2000" [(ngModel)]="text"></textarea>
          </pj-field>
        </form>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!done()) { <button type="submit" form="trl-petition-form" class="pj-btn pj-btn-main" [disabled]="busy()">File the petition</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlPetitionComponent {
  readonly open = input(false);
  readonly licence = input<TrlMyLicence | null>(null);
  readonly closed = output<void>();
  readonly filed = output<void>();
  private trl = inject(TrlService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal<{ caseNo: string; message: string } | null>(null);
  readonly money = moneyWhole;
  text = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.text = '';
        this.problem.set('');
        this.done.set(null);
      });
    });
  }

  send(): void {
    const l = this.licence();
    if (!l) return;
    if (this.text.trim().length < 20) return this.problem.set('Say why the renewal was late, in a sentence or two.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ caseNo: string; message: string }>(`/portal/licences/${encodeURIComponent(l.licenceNo)}/petitions`, { year: l.year, text: this.text.trim() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.done.set(r);
        this.filed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
