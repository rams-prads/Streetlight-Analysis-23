import { Component, OnInit, inject, input, model, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvGrievanceDay } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { dayText } from '../grv-utils';
import { clockText } from '../petition-utils';
import { GrvScanFileComponent } from './grv-scan-file.component';

export interface PetitionDraft {
  letterRef: string;
  letterDate: string;
  dayId: string;
}

export const noPetition = (): PetitionDraft => ({ letterRef: '', letterDate: '', dayId: '' });

export function petitionBody(d: PetitionDraft): { [k: string]: string | null } {
  return { letterRef: d.letterRef, letterDate: d.letterDate || null, dayId: d.dayId || null };
}

/** A written petition: its scan, its date, and a turn at a grievance day (SRS GRV-FR-003). `only` leaves just the day. */
@Component({
  selector: 'app-grv-petition-fields',
  standalone: true,
  imports: [FormsModule, FieldComponent, GrvScanFileComponent],
  template: `
    <div class="wtr-form-grid">
      @if (!only()) {
        <div id="grv-letter" tabindex="-1">
          <app-grv-scan-file label="The petition, scanned" [optional]="false" [problem]="value().letterRef ? '' : error()" [ref]="value().letterRef" (refChange)="set('letterRef', $event)" (working)="working.emit($event)" />
        </div>
        <pj-field label="Date on the petition" [optional]="true"><input class="pj-input" type="date" name="petitionDate" [max]="today" [ngModel]="value().letterDate" (ngModelChange)="set('letterDate', $event)" /></pj-field>
      }
      <pj-field label="Grievance day" [optional]="!only()" [error]="only() ? error() : ''" [hint]="failed() ? 'The days could not be loaded. Try again in a moment.' : loaded() && !days().length ? 'No grievance day is planned with turns left' : 'They are told their turn and time by SMS'">
        <select class="pj-input" name="dayId" [ngModel]="value().dayId" (ngModelChange)="set('dayId', $event)">
          <option value="">{{ only() ? 'Choose a day' : 'No hearing for now' }}</option>
          @for (d of days(); track d.id) { <option [value]="d.id">{{ dayText(d.heldOn) }}, {{ clockText(d.startsAt) }}, {{ d.place }} ({{ d.left }} left)</option> }
        </select>
      </pj-field>
    </div>`,
})
export class GrvPetitionFieldsComponent implements OnInit {
  readonly value = model.required<PetitionDraft>();
  readonly error = input('');
  readonly only = input(false);
  readonly working = output<boolean>();
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly clockText = clockText;
  readonly days = signal<GrvGrievanceDay[]>([]);
  readonly loaded = signal(false);
  readonly failed = signal(false);
  readonly today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

  ngOnInit(): void {
    this.grv.get<Page<GrvGrievanceDay>>('/petitions/days', { when: 'coming', limit: 100 }).subscribe({
      next: (p) => { this.days.set(p.items.filter((d) => d.left > 0)); this.loaded.set(true); },
      error: () => this.failed.set(true),
    });
  }

  set(key: keyof PetitionDraft, v: string): void {
    this.value.update((x) => ({ ...x, [key]: v }));
  }
}
