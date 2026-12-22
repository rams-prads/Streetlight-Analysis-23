import { NgTemplateOutlet } from '@angular/common';
import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { GrvAccess, GrvDriver, GrvHappinessIndex, GrvIndexRow } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { grvErrorText, plural } from '../grv-utils';
import { PARTS, TOUCHES, changeText, driverName, driverText, ends, monthChoices, serviceName } from '../insight-utils';
import { AnswersAsked, GrvAnswersComponent } from '../parts/grv-answers.component';

/** The Citizen Happiness Index on one screen (SRS GRV-FR-030): the number, how it moved, where it is best and worst, and why. */
@Component({
  selector: 'app-grv-happiness',
  standalone: true,
  imports: [...PJ_UI, NgTemplateOutlet, GrvAnswersComponent],
  templateUrl: './grv-happiness.component.html',
})
export class GrvHappinessComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly plural = plural;
  readonly months = monthChoices();
  readonly touches = TOUCHES;
  readonly partInfo = PARTS;
  readonly driverText = driverText;
  readonly driverName = driverName;
  readonly serviceName = serviceName;
  readonly month = signal(this.months[0].code);
  readonly d = signal<GrvHappinessIndex | null>(null);
  readonly failed = signal('');
  readonly asked = signal<AnswersAsked | null>(null);
  readonly change = computed(() => { const d = this.d(); return d ? changeText({ change: d.change, unit: '%', better: 'up' }) : null; });
  readonly wards = computed(() => ends(this.d()?.wards ?? []));
  /** What the number leaves out, said beside it. */
  readonly missing = computed(() => PARTS.filter((p) => this.d()?.parts[p.key] === null && this.d()!.weights[p.key] > 0).map((p) => p.label.toLowerCase()));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    const month = this.month();
    this.failed.set('');
    this.grv.get<GrvHappinessIndex>('/happiness', { month }).subscribe({ next: (d) => { if (this.month() === month) this.d.set(d); }, error: (e) => this.failed.set(grvErrorText(e)) });
  }

  setMonth(code: string): void {
    this.month.set(code);
    this.load();
  }

  short(label: string): string {
    return label.slice(0, 3);
  }

  see(heading: string, filters: { [key: string]: string }): void {
    this.asked.set({ heading, filters });
  }

  seeDriver(d: GrvDriver): void {
    this.see(`Unhappy: ${driverName(d)}`, { level: 'UNHAPPY', touch: d.touch, ...(d.touch === 'COMPLAINT' ? { categoryCode: d.key } : { moduleCode: d.key }) });
  }

  seeRow(by: 'wardId' | 'departmentCode' | 'moduleCode', r: GrvIndexRow): void {
    this.see(by === 'moduleCode' ? serviceName(r.key, r.name) : r.name, { [by]: r.key });
  }
}
