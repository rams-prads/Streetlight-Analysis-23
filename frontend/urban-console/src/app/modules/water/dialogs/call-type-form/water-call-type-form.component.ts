import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterCallType, WaterCrewOptions } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { FieldComponent } from '../../../../shared/ui';
import { PRIORITIES } from '../../call-utils';
import { errorText } from '../../water-utils';

/** One line of the call-for-service list (SRS WTR-FR-028). */
@Component({
  selector: 'app-water-call-type-form',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="wtr-inline-form">
      <pj-field label="Urgency"><select class="pj-input" [(ngModel)]="f.priority">@for (p of priorities; track p.value) { <option [value]="p.value">{{ p.en }}</option> }</select></pj-field>
      <pj-field label="Hours to reach the place" [optional]="true"><input class="pj-input short" type="number" min="1" max="720" [(ngModel)]="f.respondHours" /></pj-field>
      <pj-field label="Hours to fix it"><input class="pj-input short" type="number" min="1" max="2160" [(ngModel)]="f.resolveHours" /></pj-field>
      <pj-field label="Who goes"><select class="pj-input" [(ngModel)]="f.skill">@for (s of skills(); track s.code) { <option [value]="s.code">{{ s.en }}</option> }</select></pj-field>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.onSite" /><span>Closed at the place, with a photo and location</span></label>
      <pj-field label="First steps for the crew" [optional]="true"><textarea class="pj-input" rows="4" maxlength="1000" [(ngModel)]="f.firstSteps"></textarea></pj-field>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>In use: it can be chosen</span></label>
      @if (error()) { <p class="wtr-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>
  `,
})
export class WaterCallTypeFormComponent implements OnInit {
  readonly type = input.required<WaterCallType>();
  readonly skills = input.required<WaterCrewOptions['skills']>();
  readonly saved = output<WaterCallType>();
  readonly cancelled = output<void>();
  private water = inject(WaterService);
  readonly priorities = PRIORITIES;
  readonly busy = signal(false);
  readonly error = signal('');
  f: any = {};

  ngOnInit(): void {
    const t = this.type();
    this.f = { priority: t.priority, respondHours: t.respondHours, resolveHours: t.resolveHours, skill: t.skill, onSite: t.onSite, firstSteps: t.firstSteps || '', isActive: t.isActive };
  }

  save(): void {
    const f = this.f;
    const respond = f.respondHours ? Math.round(Number(f.respondHours)) : null;
    const resolve = Math.round(Number(f.resolveHours));
    if (!(resolve >= 1)) return this.error.set('The time to fix it has to be at least 1 hour.');
    if (respond && respond > resolve) return this.error.set('The time to reach the place cannot be longer than the time to fix it.');
    this.busy.set(true);
    this.error.set('');
    this.water.put<WaterCallType>(`/call-types/${this.type().code}`, { ...f, respondHours: respond, resolveHours: resolve, firstSteps: f.firstSteps.trim() || null }).subscribe({
      next: (t) => { this.busy.set(false); this.saved.emit(t); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${errorText(e)}`); },
    });
  }
}
