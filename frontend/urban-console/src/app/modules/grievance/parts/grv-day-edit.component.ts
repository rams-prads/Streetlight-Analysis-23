import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvGrievanceDay } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText, plural } from '../grv-utils';

/** A grievance day (SRS GRV-FR-003): when, where, who hears people, and how many. Or its cancelling. */
@Component({
  selector: 'app-grv-day-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      @if (cancelling()) {
        <p>{{ day()!.booked ? plural(day()!.booked, 'person', 'people') + ' with a turn will be told, and their petitions wait for another day.' : 'Nobody has a turn yet.' }}</p>
        <pj-field label="Why it is cancelled"><textarea class="pj-input" rows="3" maxlength="500" [(ngModel)]="reason"></textarea></pj-field>
      } @else {
        <pj-field label="Date"><input class="pj-input" type="date" [min]="today" [(ngModel)]="f.heldOn" /></pj-field>
        <pj-field label="Starts at"><input class="pj-input short" type="time" [(ngModel)]="f.startsAt" /></pj-field>
        <pj-field label="Place"><input class="pj-input" maxlength="200" [(ngModel)]="f.place" autocomplete="off" /></pj-field>
        <pj-field label="Who hears people" [hint]="failed() ? 'The officers could not be loaded. Try again in a moment.' : ''">
          <select class="pj-input" [(ngModel)]="f.presiding"><option value="">Choose a senior officer</option>@for (o of officers(); track o.username) { <option [value]="o.username">{{ o.name }}</option> }</select>
        </pj-field>
        <pj-field label="How many people" hint="At most 100"><input class="pj-input short" type="number" min="1" max="100" [(ngModel)]="f.seats" /></pj-field>
        <pj-field label="Minutes for each" hint="Used to tell people about when to come"><input class="pj-input short" type="number" min="2" max="60" [(ngModel)]="f.minutesEach" /></pj-field>
        @if (day()?.booked) { <p class="ptx-muted">{{ plural(day()!.booked, 'person has', 'people have') }} a turn. They are told by SMS if the date, time or place changes.</p> }
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ cancelling() ? 'Cancel this day' : day() ? 'Save' : 'Add the day' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">{{ cancelling() ? 'Keep it' : 'Close' }}</button>
      </div>
    </div>`,
})
export class GrvDayEditComponent implements OnInit {
  readonly day = input<GrvGrievanceDay | null>(null);
  readonly cancelling = input(false);
  readonly start = input<{ seats: number; minutesEach: number }>({ seats: 40, minutesEach: 10 });
  readonly saved = output<GrvGrievanceDay>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly plural = plural;
  readonly busy = signal(false);
  readonly failed = signal(false);
  readonly error = signal('');
  readonly officers = signal<{ username: string; name: string }[]>([]);
  readonly today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  reason = '';
  f = { heldOn: '', startsAt: '10:30', place: '', presiding: '', seats: 40, minutesEach: 10, note: null as string | null };

  ngOnInit(): void {
    const d = this.day();
    this.f = d ? { heldOn: d.heldOn, startsAt: d.startsAt, place: d.place, presiding: d.presiding, seats: d.seats, minutesEach: d.minutesEach, note: d.note } : { ...this.f, ...this.start() };
    if (!this.cancelling()) this.grv.get<{ username: string; name: string }[]>('/petitions/officers').subscribe({ next: (o) => this.officers.set(o), error: () => this.failed.set(true) });
  }

  save(): void {
    const f = this.f;
    const whole = (v: number, a: number, b: number) => Number.isInteger(Number(v)) && Number(v) >= a && Number(v) <= b;
    this.error.set(this.cancelling() ? (this.reason.trim().length < 5 ? 'Say why (5 letters or more).' : '')
      : !f.heldOn ? 'Choose the date.' : !f.startsAt ? 'Choose when it starts.' : f.place.trim().length < 3 ? 'Say where it is held.' : !f.presiding ? 'Choose who hears people.'
        : !whole(f.seats, 1, 100) ? 'Take between 1 and 100 people.' : !whole(f.minutesEach, 2, 60) ? 'Give each between 2 and 60 minutes.' : '');
    if (this.error()) return;
    const d = this.day();
    const body = { ...f, place: f.place.trim(), seats: Number(f.seats), minutesEach: Number(f.minutesEach) };
    this.busy.set(true);
    (this.cancelling() ? this.grv.post<GrvGrievanceDay>(`/petitions/days/${d!.id}/cancel`, { reason: this.reason.trim() })
      : d ? this.grv.put<GrvGrievanceDay>(`/petitions/days/${d.id}`, body) : this.grv.post<GrvGrievanceDay>('/petitions/days', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
