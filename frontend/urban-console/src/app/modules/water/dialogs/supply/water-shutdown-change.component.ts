import { Component, OnInit, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterShutdown } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

type Action = 'MOVE' | 'CANCEL' | 'OVER';

/** Give a shutdown a new time, call it off, or say the water is back. Everyone told before is told again (SRS WTR-FR-025). */
@Component({
  selector: 'app-water-shutdown-change',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="words().heading" [saveText]="words().save" [danger]="action() === 'CANCEL'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      @if (action() === 'MOVE') {
        <div class="wtr-form-grid">
          @if (!begun()) { <pj-field label="From" [error]="err('chg-from')"><input id="chg-from" class="pj-input" type="datetime-local" name="from" [(ngModel)]="from" /></pj-field> }
          <pj-field label="To" [error]="err('chg-to')"><input id="chg-to" class="pj-input" type="datetime-local" name="to" [(ngModel)]="to" /></pj-field>
        </div>
      }
      <pj-field [label]="words().note" hint="Sent by SMS to everyone who was told of it" [error]="err('chg-note')"><textarea id="chg-note" class="pj-input" rows="2" maxlength="300" name="note" [(ngModel)]="note"></textarea></pj-field>
    </app-water-dialog>
  `,
})
export class WaterShutdownChangeComponent extends WaterForm<WaterShutdown> implements OnInit {
  readonly shutdown = input.required<WaterShutdown>();
  readonly action = input.required<Action>();
  readonly begun = signal(false);
  from = '';
  to = '';
  note = '';
  readonly words = computed(() => ({
    MOVE: { heading: 'Change the time', save: 'Change it and tell everyone', note: 'Why the time changes' },
    CANCEL: { heading: 'Call off the shutdown', save: 'Call it off and tell everyone', note: 'Why it is called off' },
    OVER: { heading: 'The water is back', save: 'Close it and tell everyone', note: 'What was done' },
  })[this.action()]);

  ngOnInit(): void {
    const s = this.shutdown();
    this.begun.set(new Date(utc(s.startsAt)) <= new Date());
    this.from = local(s.startsAt);
    this.to = local(s.endsAt);
  }

  save(): void {
    const move = this.action() === 'MOVE';
    const from = new Date(this.from);
    const to = new Date(this.to);
    if (!this.fine([[move && !this.begun() && (!this.from || from <= new Date()), 'chg-from', 'Give a time still to come'], [move && (!this.to || to <= from || to <= new Date()), 'chg-to', 'Give an end still to come, after the start'],
      [this.note.trim().length < 5, 'chg-note', 'Write a line for the people there (5 letters or more)']])) return;
    this.send(this.water.post(`/supply/shutdowns/${encodeURIComponent(this.shutdown().shutdownNo)}/change`, { action: this.action(), note: this.note.trim(), startsAt: move && !this.begun() ? from.toISOString() : null, endsAt: move ? to.toISOString() : null }), 'chg-note');
  }
}

/** The server's times are UTC; without a zone mark the browser would read them as local. */
function utc(t: string): string {
  return /Z|[+-]\d\d:\d\d$/.test(t) ? t : `${t}Z`;
}

function local(t: string): string {
  const d = new Date(utc(t));
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}
