import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlMobileUnit } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** A food truck, gas cart or night market (TRL-T25), and its gas and fire check: cylinders, regulator, hose and extinguisher. */
@Component({
  selector: 'app-trl-unit',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="u()?.name || 'Food truck'" (closed)="closed.emit()">
      @if (u(); as k) {
        <div class="trl-panel">
          <p class="trl-note"><span class="pj-mono">{{ k.licenceNo }}</span>, {{ k.kindText.toLowerCase() }}{{ k.stalls > 1 ? ', ' + k.stalls + ' stalls' : '' }}. Run by {{ k.operator }}.</p>
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>Where</dt><dd>{{ k.place }}</dd></div>
            <div class="pj-summary-row"><dt>When</dt><dd>{{ k.hours }}</dd></div>
            <div class="pj-summary-row"><dt>Licence to</dt><dd>{{ date(k.validTo) }}</dd></div>
            <div class="pj-summary-row"><dt>Last gas check</dt><dd>{{ k.gasCheckedOn ? date(k.gasCheckedOn) : 'None yet' }}{{ k.gasNote ? ': ' + k.gasNote : '' }}</dd></div>
            <div class="pj-summary-row"><dt>Next check due</dt><dd>{{ date(k.gasDue) }}</dd></div>
          </dl>
          @if (message()) {
            <pj-confirmation heading="Check recorded" refLabel="Licence" [reference]="k.licenceNo"><p>{{ message() }}</p></pj-confirmation>
          } @else if (canCheck()) {
            <fieldset class="trl-fieldset">
              <legend>The gas and fire check today</legend>
              <label class="pj-choice"><input type="radio" name="ok" [value]="true" [(ngModel)]="ok" /><span>Passed: cylinders, regulator, hose and extinguisher in order</span></label>
              <label class="pj-choice"><input type="radio" name="ok" [value]="false" [(ngModel)]="ok" /><span>Failed: no cooking with gas until it passes</span></label>
            </fieldset>
            <pj-field [label]="ok === false ? 'What failed' : 'Note'" [hint]="ok === false ? 'The operator is told what to put right' : 'Optional'">
              <textarea class="pj-input" name="note" rows="2" maxlength="1000" [(ngModel)]="note"></textarea>
            </pj-field>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (canCheck() && !message() && u()) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="save()">Record the check</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlUnitComponent {
  readonly open = input(false);
  readonly unit = input<TrlMobileUnit | null>(null);
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly u = signal<TrlMobileUnit | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly message = signal('');
  readonly date = dateText;
  readonly canCheck = computed(() => this.permissions().includes('vending.enforce'));
  ok: boolean | null = true;
  note = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const u = this.unit();
      untracked(() => {
        if (!open) return;
        this.u.set(u);
        this.ok = true;
        this.note = '';
        this.problem.set('');
        this.message.set('');
      });
    });
  }

  save(): void {
    const k = this.u();
    if (!k || this.ok === null) return;
    if (this.ok === false && this.note.trim().length < 3) return this.problem.set('Say what failed.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ unit: TrlMobileUnit; message: string }>(`/vending/units/${encodeURIComponent(k.licenceNo)}/gas-check`, { ok: this.ok, note: this.note.trim() || null }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.u.set(r.unit);
        this.message.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
