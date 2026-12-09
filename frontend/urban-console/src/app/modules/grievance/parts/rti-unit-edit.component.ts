import { Component, OnChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiUnit } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** Who answers one RTI unit's applications (GRV-G21, G23): its PIO, the assistant PIOs at the counters, the appellate authority. */
@Component({
  selector: 'app-rti-unit-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <datalist id="rti-people">@for (p of people(); track p.username) { <option [value]="p.username">{{ p.name }}</option> }</datalist>
      <pj-field label="Public Information Officer" hint="The account's sign-in e-mail. They reply to this unit's applications.">
        <input class="pj-input" list="rti-people" [(ngModel)]="f.pio" autocomplete="off" />
      </pj-field>
      <pj-field label="Assistant PIOs" [optional]="true" hint="Sign-in e-mails, separated by commas. They receive applications at counters (5 more days).">
        <input class="pj-input" list="rti-people" [(ngModel)]="f.apio" autocomplete="off" />
      </pj-field>
      <pj-field label="First appellate authority" hint="An officer senior to the PIO; hears first appeals">
        <input class="pj-input" list="rti-people" [(ngModel)]="f.appellate" autocomplete="off" />
      </pj-field>
      <pj-field label="What it holds" [optional]="true" hint="Shown to staff when sending an application on">
        <textarea class="pj-input" rows="2" [(ngModel)]="f.subjects"></textarea>
      </pj-field>
      <pj-field label="Words that point to it" [optional]="true" hint="Separated by commas; an application with these words comes here">
        <textarea class="pj-input" rows="2" [(ngModel)]="f.keywords"></textarea>
      </pj-field>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>Takes applications</span></label>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button></div>
    </div>
  `,
})
export class RtiUnitEditComponent implements OnChanges {
  readonly unit = input.required<RtiUnit>();
  readonly people = input<{ username: string; name: string }[]>([]);
  readonly saved = output<RtiUnit>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly busy = signal(false);
  readonly error = signal('');
  f: any = {};

  ngOnChanges(): void {
    const u = this.unit();
    this.f = {
      pio: u.pio?.username || '', apio: (u.apio || []).filter(Boolean).map((p) => p!.username).join(', '), appellate: u.appellate?.username || '',
      subjects: u.subjectsEn || '', keywords: (u.keywords || []).join(', '), isActive: u.isActive,
    };
    this.error.set('');
  }

  save(): void {
    const f = this.f;
    const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);
    if (!f.pio.trim() || !f.appellate.trim()) {
      this.error.set('Name both the PIO and the appellate authority.');
      return;
    }
    if (f.pio.trim() === f.appellate.trim()) {
      this.error.set('The appellate authority has to be a different, more senior officer than the PIO.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.grv.patch<RtiUnit>(`/rti/units/${this.unit().code}`, {
      pioUsername: f.pio.trim(), apioUsernames: split(f.apio), appellateUsername: f.appellate.trim(), subjectsEn: f.subjects.trim() || null,
      keywords: split(f.keywords), isActive: f.isActive,
    }).subscribe({
      next: (u) => {
        this.busy.set(false);
        this.saved.emit(u);
      },
      error: (e) => {
        this.busy.set(false);
        this.error.set(`Not saved: ${grvErrorText(e)}`);
      },
    });
  }
}
