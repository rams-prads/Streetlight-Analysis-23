import { Component, HostListener, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess, WaterCrew, WaterCrewOptions } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { WEEKDAYS } from '../../call-utils';
import { errorText } from '../../water-utils';
import { WaterWardPickComponent } from '../water-ward-pick.component';

/** Add or change a crew (SRS WTR-FR-029). */
@Component({
  selector: 'app-water-crew-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent, WaterWardPickComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="crew-title">
      <div class="ptx-modal-head"><h2 id="crew-title">{{ crew() ? 'Change the crew' : 'Add a crew' }}</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); save()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <div class="wtr-form-grid">
            <pj-field label="Name" [error]="err('crew-name')"><input id="crew-name" class="pj-input" name="name" maxlength="100" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
            <pj-field label="Lead" hint="The jobs come to them" [error]="err('crew-lead')">
              <select id="crew-lead" class="pj-input" name="lead" [(ngModel)]="f.leadUsername"><option value="">Choose a person</option>@for (p of options().people; track p.username) { <option [value]="p.username">{{ p.name }}</option> }</select>
            </pj-field>
          </div>
          <fieldset class="pj-choices" id="crew-skills" tabindex="-1">
            <legend>What it can do</legend>
            @for (s of options().skills; track s.code) { <label class="pj-choice"><input type="checkbox" [checked]="f.skills.includes(s.code)" (change)="flip(f.skills, s.code)" /><span>{{ s.en }}</span></label> }
            @if (err('crew-skills')) { <p class="wtr-error" role="alert">{{ err('crew-skills') }}</p> }
          </fieldset>
          <pj-field label="Others in the crew" [optional]="true">
            <div class="wtr-choices">@for (p of options().people; track p.username) { @if (p.username !== f.leadUsername) { <label class="pj-choice"><input type="checkbox" [checked]="f.members.includes(p.username)" (change)="flip(f.members, p.username)" /><span>{{ p.name }}</span></label> } }</div>
          </pj-field>
          <pj-field label="Wards" hint="Leave empty for every ward" [optional]="true"><app-water-ward-pick [wards]="access().wards" [(value)]="f.wardIds" empty="Every ward" /></pj-field>
          <fieldset class="pj-choices" id="crew-days" tabindex="-1">
            <legend>Days on duty</legend>
            <div class="wtr-choices">@for (d of days; track d.value) { <label class="pj-choice"><input type="checkbox" [checked]="f.weekdays.includes(d.value)" (change)="flip(f.weekdays, d.value)" /><span>{{ d.en }}</span></label> }</div>
            @if (err('crew-days')) { <p class="wtr-error" role="alert">{{ err('crew-days') }}</p> }
          </fieldset>
          <div class="wtr-form-grid">
            <pj-field label="From" hint="The same time in both: day and night"><input class="pj-input short" type="time" name="startsAt" [(ngModel)]="f.startsAt" /></pj-field>
            <pj-field label="To"><input class="pj-input short" type="time" name="endsAt" [(ngModel)]="f.endsAt" /></pj-field>
          </div>
          @if (crew()) { <label class="pj-choice"><input type="checkbox" name="isActive" [(ngModel)]="f.isActive" /><span>In use: complaints can go to it</span></label> }
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ crew() ? 'Save' : 'Add the crew' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="cancel()" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterCrewFormComponent implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly crew = input<WaterCrew | null>(null);
  readonly options = input.required<WaterCrewOptions>();
  /** The crew as saved, or null when nothing was. */
  readonly closed = output<WaterCrew | null>();
  private water = inject(WaterService);
  readonly days = WEEKDAYS;
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  f: any = { name: '', leadUsername: '', members: [], skills: [], wardIds: [], weekdays: [0, 1, 2, 3, 4, 5, 6], startsAt: '00:00', endsAt: '00:00', isActive: true };

  ngOnInit(): void {
    const k = this.crew();
    if (k) this.f = { name: k.name, leadUsername: k.leadUsername, members: [...k.members], skills: [...k.skills], wardIds: [...k.wardIds], weekdays: [...k.weekdays], startsAt: k.startsAt, endsAt: k.endsAt, isActive: k.isActive };
  }

  @HostListener('document:keydown.escape')
  cancel(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  flip<T>(list: T[], v: T): void {
    const i = list.indexOf(v);
    if (i < 0) list.push(v);
    else list.splice(i, 1);
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  save(): void {
    const f = this.f;
    const list: PjFormError[] = [];
    if (f.name.trim().length < 3) list.push({ fieldId: 'crew-name', text: 'Give the crew a name of 3 letters or more' });
    if (!f.leadUsername) list.push({ fieldId: 'crew-lead', text: 'Choose who leads it' });
    if (!f.skills.length) list.push({ fieldId: 'crew-skills', text: 'Choose what the crew can do' });
    if (!f.weekdays.length) list.push({ fieldId: 'crew-days', text: 'Choose the days it is on duty' });
    this.errors.set(list);
    if (list.length) return;
    const body = { ...f, name: f.name.trim(), startsAt: f.startsAt || '00:00', endsAt: f.endsAt || '00:00' };
    this.busy.set(true);
    const k = this.crew();
    (k ? this.water.put<WaterCrew>(`/crews/${k.id}`, body) : this.water.post<WaterCrew>('/crews', body)).subscribe({
      next: (x) => { this.busy.set(false); this.closed.emit(x); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'crew-name', text: `Not saved: ${errorText(e)}` }]); },
    });
  }
}
