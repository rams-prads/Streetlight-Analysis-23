import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlMyLicence } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** Lets a licence renew by itself each year, or stops it: what happens and when, said before the trader agrees. */
@Component({
  selector: 'app-trl-auto',
  standalone: true,
  imports: [SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="licence()?.auto?.on ? 'This licence renews by itself' : 'Let it renew by itself'" (closed)="closed.emit()">
      @if (licence(); as l) {
        <div class="trl-panel">
          <p class="trl-note">{{ l.name }}, licence <span class="pj-mono">{{ l.licenceNo }}</span>.</p>
          @if (l.auto.on) {
            <p>You agreed on {{ date(l.auto.since) }}. Each year the licence renews on its own, and you are told the fee and the last day to pay it.</p>
            <p>If you stop it, you renew by hand each year before the licence ends. A year already renewed stays as it is.</p>
          } @else {
            <p>When the licence year ends on {{ date(l.validTo) }}, the licence carries on without a form.</p>
            <ol class="trl-steps">
              <li>You get a reminder before the year ends.</li>
              <li>The licence renews, and you are told the fee and the last day to pay.</li>
              <li>Pay by that day and no late fee is added. If it is not paid, the licence ends as not renewed.</li>
            </ol>
            <p class="trl-note">If the trade, its place or its size changes, apply for the change first. You can stop this at any time.</p>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      }
      @if (licence(); as l) {
        <div pjPanelFoot class="trl-foot">
          <button type="button" class="pj-btn" [class.pj-btn-main]="!l.auto.on" [class.pj-btn-danger]="l.auto.on" [disabled]="busy()" (click)="save(!l.auto.on)">{{ l.auto.on ? 'Stop it renewing by itself' : 'I agree, renew it by itself' }}</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        </div>
      }
    </pj-side-panel>
  `,
})
export class TrlAutoComponent {
  readonly open = input(false);
  readonly licence = input<TrlMyLicence | null>(null);
  readonly closed = output<void>();
  readonly saved = output<string>();
  private trl = inject(TrlService);
  readonly date = dateText;
  readonly busy = signal(false);
  readonly problem = signal('');

  constructor() {
    effect(() => {
      if (this.open()) untracked(() => this.problem.set(''));
    });
  }

  save(on: boolean): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string }>(`/portal/licences/${encodeURIComponent(this.licence()!.licenceNo)}/auto-renewal`, { on }).subscribe({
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
