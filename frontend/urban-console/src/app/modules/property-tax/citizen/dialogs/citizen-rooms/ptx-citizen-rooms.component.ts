import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PropertyDetail } from '../../../../../core/models/ptx.model';
import { Accommodation, AccommodationKind } from '../../../../../core/models/ptx-more.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { PtxService } from '../../../../../core/services/ptx.service';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../../shared/ui';
import { errorText, todayIso } from '../../../ptx-utils';

/** The owner says that rooms are let to guests, so they are taxed for that use from an accepted date (SRS PTX-FR-034). */
@Component({
  selector: 'app-ptx-citizen-rooms',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    @if (filed(); as d) {
      <pj-confirmation [heading]="L('Declaration received', 'ప్రకటన అందింది')" [refLabel]="L('Your declaration number', 'మీ ప్రకటన సంఖ్య')" [reference]="d.declarationNo">
        <p>{{ L('An officer checks it and tells you by message. Your tax does not change until then.', 'అధికారి పరిశీలించి సందేశం ద్వారా తెలియజేస్తారు. అప్పటి వరకు మీ పన్ను మారదు.') }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="done.emit()">{{ L('Back to the property', 'ఆస్తికి తిరిగి') }}</button></div>
      </pj-confirmation>
    } @else {
      <form class="pj-citizen-card" (submit)="$event.preventDefault(); send()" novalidate>
        <pj-error-summary [errors]="errors()" />
        <pj-field [label]="L('What kind of place is it?', 'ఇది ఎలాంటి వసతి?')" [error]="err('room-kind')">
          <select id="room-kind" class="pj-input" name="kind" [(ngModel)]="f.kind"><option value="">{{ L('Choose…', 'ఎంచుకోండి…') }}</option>@for (k of kinds(); track k.code) { <option [value]="k.code">{{ L(k.name, k.nameTe) }}</option> }</select>
        </pj-field>
        <div class="ptx-form-grid">
          <pj-field [label]="L('Rooms let', 'అద్దె గదులు')" [error]="err('room-rooms')"><input id="room-rooms" class="pj-input short" type="number" min="1" inputmode="numeric" name="rooms" [(ngModel)]="f.rooms" /></pj-field>
          <pj-field [label]="L('Beds', 'పడకలు')" [error]="err('room-beds')"><input id="room-beds" class="pj-input short" type="number" min="1" inputmode="numeric" name="beds" [(ngModel)]="f.beds" /></pj-field>
          <pj-field [label]="L('Which floor?', 'ఏ అంతస్తు?')" [error]="err('room-floor')">
            <select id="room-floor" class="pj-input" name="floor" [(ngModel)]="f.floorNo">@for (n of floors(); track n) { <option [ngValue]="n">{{ floor(n) }}</option> }</select>
          </pj-field>
          <pj-field [label]="L('Area of the rooms (sq ft)', 'గదుల విస్తీర్ణం (చ.అ.)')" [error]="err('room-area')"><input id="room-area" class="pj-input short" type="number" min="1" inputmode="decimal" name="area" [(ngModel)]="f.areaSqft" /></pj-field>
          <pj-field [label]="L('Let since', 'ఎప్పటి నుండి')" [error]="err('room-from')"><input id="room-from" class="pj-input" type="date" name="from" [max]="today" [(ngModel)]="f.startedOn" /></pj-field>
        </div>
        <pj-field [label]="L('Anything else we should know', 'ఇంకేమైనా తెలియజేయాలా')" [optional]="true"><textarea class="pj-input" rows="2" name="note" [(ngModel)]="f.note"></textarea></pj-field>
        <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Send the declaration', 'ప్రకటన పంపండి') }}</button></div>
      </form>
    }
  `,
})
export class PtxCitizenRoomsComponent implements OnInit {
  readonly property = input.required<PropertyDetail>();
  readonly mobile = input.required<string>();
  readonly done = output<void>();
  private ptx = inject(PtxService);
  private i18n = inject(PtxI18nService);
  readonly kinds = signal<AccommodationKind[]>([]);
  /** Only floors on the property's record. */
  readonly floors = computed(() => [...new Set(this.property().floors.map((f) => f.floorNo))].sort((a, b) => a - b));
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly filed = signal<Accommodation | null>(null);
  readonly today = todayIso();
  f = { kind: '', rooms: null as number | null, beds: null as number | null, floorNo: null as number | null, areaSqft: null as number | null, startedOn: '', note: '' };

  ngOnInit(): void {
    this.f.floorNo = this.floors()[0] ?? null;
    this.ptx.get<AccommodationKind[]>('/accommodation/kinds').subscribe({ next: (k) => this.kinds.set(k), error: (e) => this.errors.set([{ fieldId: 'room-kind', text: errorText(e) }]) });
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  floor(n: number): string {
    if (n === 0) return this.L('Ground floor', 'గ్రౌండ్ ఫ్లోర్');
    return n < 0 ? this.L(`Cellar ${-n}`, `సెల్లార్ ${-n}`) : this.L(`Floor ${n}`, `${n}వ అంతస్తు`);
  }

  send(): void {
    const f = this.f;
    const rules: [boolean, string, string, string][] = [
      [!f.kind, 'room-kind', 'Choose the kind of place', 'వసతి రకం ఎంచుకోండి'],
      [!(Number(f.rooms) >= 1), 'room-rooms', 'Enter how many rooms are let', 'ఎన్ని గదులు అద్దెకు ఇచ్చారో రాయండి'],
      [!(Number(f.beds) >= 1), 'room-beds', 'Enter how many beds', 'ఎన్ని పడకలో రాయండి'],
      [f.floorNo === null, 'room-floor', 'Choose the floor', 'అంతస్తు ఎంచుకోండి'],
      [!(Number(f.areaSqft) > 0), 'room-area', 'Enter the area of the rooms', 'గదుల విస్తీర్ణం రాయండి'],
      [!f.startedOn || f.startedOn > this.today, 'room-from', 'Choose a date that is not in the future', 'భవిష్యత్తు కాని తేదీ ఎంచుకోండి'],
    ];
    this.errors.set(rules.filter(([wrong]) => wrong).map(([, fieldId, en, te]) => ({ fieldId, text: this.L(en, te) })));
    if (this.errors().length) return;
    this.busy.set(true);
    this.ptx.post<Accommodation>('/accommodation', { ...f, upin: this.property().upin, mobile: this.mobile(), note: f.note.trim() || null }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.filed.set(d);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'room-area', text: `${this.L('The declaration was not sent', 'ప్రకటన పంపబడలేదు')}: ${errorText(e)}` }]);
      },
    });
  }
}
