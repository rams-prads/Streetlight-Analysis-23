import { Component, OnInit, inject, input, model, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvRepresentative } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { GrvScanFileComponent } from './grv-scan-file.component';

export interface ReferDraft {
  representativeId: string;
  letterNo: string;
  letterDate: string;
  letterRef: string;
}

export const noReferral = (): ReferDraft => ({ representativeId: '', letterNo: '', letterDate: '', letterRef: '' });

/** What the server takes: empty boxes left out. */
export function referBody(d: ReferDraft): { [k: string]: string | null } {
  return { representativeId: d.representativeId, letterNo: d.letterNo.trim() || null, letterDate: d.letterDate || null, letterRef: d.letterRef || null };
}

/** Who sent the complaint, from the register, and their letter (SRS GRV-FR-008). */
@Component({
  selector: 'app-grv-refer-fields',
  standalone: true,
  imports: [FormsModule, FieldComponent, GrvScanFileComponent],
  template: `
    <div class="wtr-form-grid">
      <pj-field label="Who sent it" [error]="error()" [hint]="failed() ? 'The register could not be loaded. Try again in a moment.' : ''">
        <select id="grv-rep" class="pj-input" name="representativeId" [ngModel]="value().representativeId" (ngModelChange)="set('representativeId', $event)">
          <option value="">{{ typed() ? 'Someone not in the register' : 'Choose one' }}</option>
          @for (r of people(); track r.id) { <option [value]="r.id">{{ r.title }}</option> }
        </select>
      </pj-field>
      @if (value().representativeId) {
        <pj-field label="Number on their letter" [optional]="true"><input class="pj-input" name="letterNo" maxlength="80" [ngModel]="value().letterNo" (ngModelChange)="set('letterNo', $event)" autocomplete="off" /></pj-field>
        <pj-field label="Date on their letter" [optional]="true"><input class="pj-input" type="date" name="letterDate" [max]="today" [ngModel]="value().letterDate" (ngModelChange)="set('letterDate', $event)" /></pj-field>
        <app-grv-scan-file label="Their letter, scanned" [ref]="value().letterRef" (refChange)="set('letterRef', $event)" (working)="working.emit($event)" />
      }
    </div>`,
})
export class GrvReferFieldsComponent implements OnInit {
  readonly value = model.required<ReferDraft>();
  readonly error = input('');
  /** The form also takes a name typed by hand. */
  readonly typed = input(false);
  readonly working = output<boolean>();
  private grv = inject(GrvService);
  readonly people = signal<GrvRepresentative[]>([]);
  readonly failed = signal(false);
  readonly today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

  ngOnInit(): void {
    this.grv.get<Page<GrvRepresentative>>('/referrals/representatives', { active: true, limit: 100 }).subscribe({ next: (p) => this.people.set(p.items), error: () => this.failed.set(true) });
  }

  set(key: keyof ReferDraft, v: string): void {
    this.value.update((x) => ({ ...x, [key]: v }));
  }
}
