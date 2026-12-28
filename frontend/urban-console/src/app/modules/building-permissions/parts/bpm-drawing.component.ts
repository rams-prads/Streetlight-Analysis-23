import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmDrawing, BpmPlan, measuredLines, planPicture, saveBlob } from '../bpm-drawing';
import { errorText } from '../bpm-utils';

/** A building plan that was read: the site plan drawn from its layers, and what was measured on it. */
@Component({
  selector: 'app-bpm-drawing',
  standalone: true,
  imports: [IconComponent],
  template: `
    @if (picture(); as p) {
      <figure class="bd-plan">
        <svg [attr.viewBox]="p.box" role="img" [attr.aria-label]="'Site plan drawn from ' + (drawing().fileName || 'the drawing')" preserveAspectRatio="xMidYMid meet">
          @for (s of p.paths; track s.code) { <path [attr.d]="s.d" [attr.class]="'l-' + s.code" fill-rule="evenodd" /> }
          <path [attr.d]="p.fronts" class="l-FRONT" />
          <g class="bd-bar"><line [attr.x1]="p.bar.x1" [attr.x2]="p.bar.x2" [attr.y1]="p.bar.y" [attr.y2]="p.bar.y" /><text [attr.x]="p.bar.x2 + p.wide * 0.015" [attr.y]="p.bar.y + p.wide * 0.012" [attr.font-size]="p.wide * 0.038">{{ p.bar.text }}</text></g>
        </svg>
        <figcaption><ul>@for (k of p.key; track k.code) { <li><i [class]="'k-' + k.code"></i>{{ k.en }}</li> }</ul></figcaption>
      </figure>
    } @else if (problem()) { <p class="bd-wait" role="alert">{{ problem() }}</p> } @else { <p class="bd-wait" role="status">Drawing the plan…</p> }
    <dl class="bd-facts">@for (l of lines(); track l.label) { <div><dt>{{ l.label }}</dt><dd>{{ l.value }}</dd></div> }</dl>
    @if (file()) { <button type="button" class="pj-btn pj-btn-tertiary no-print" [disabled]="busy()" (click)="save()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> {{ drawing().fileName || 'Download the drawing' }}</button> }
  `,
  styles: `
    :host { display: grid; gap: var(--pj-space-3) var(--pj-space-5); grid-template-columns: minmax(0, 1fr); align-items: start; justify-items: start; }
    .bd-plan { width: 100%; margin: 0; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); background: var(--pj-surface); overflow: hidden; }
    svg { display: block; width: 100%; height: clamp(220px, 42vh, 340px); }
    path, line { vector-effect: non-scaling-stroke; fill: none; stroke-width: 1.5px; stroke-linejoin: round; stroke-linecap: round; }
    .l-ROAD { stroke: var(--pj-slate); stroke-width: 3px; stroke-dasharray: 9 7; }
    .l-PLOT { fill: var(--pj-canvas); stroke: var(--pj-navy); stroke-width: 2px; }
    .l-FRONT { stroke: var(--pj-saffron); stroke-width: 5px; }
    .l-BUILDING { fill: color-mix(in srgb, var(--pj-svc-bpm) 16%, var(--pj-surface)); stroke: var(--pj-svc-bpm); stroke-width: 2px; }
    .l-PARKING { fill: color-mix(in srgb, var(--pj-slate) 12%, transparent); stroke: var(--pj-slate); stroke-width: 1px; }
    .l-EV { fill: color-mix(in srgb, var(--pj-done-ink) 45%, transparent); stroke: var(--pj-done-ink); stroke-width: 1px; }
    .l-RAIN { fill: var(--pj-plan-water); stroke: var(--pj-plan-water); }
    .l-SOLAR { stroke: var(--pj-navy); stroke-dasharray: 3 4; }
    .l-EXIT { stroke: var(--pj-done-ink); stroke-width: 6px; stroke-linecap: butt; }
    .bd-bar line { stroke: var(--pj-navy); stroke-width: 3px; stroke-linecap: butt; } .bd-bar text { fill: var(--pj-navy); font-family: inherit; }
    figcaption { padding: var(--pj-space-2) var(--pj-space-3); border-top: 1px solid var(--pj-line-soft); }
    ul { display: flex; flex-wrap: wrap; gap: var(--pj-space-1) var(--pj-space-4); margin: 0; padding: 0; list-style: none; font-size: var(--pj-text-small); color: var(--pj-slate); }
    li { display: inline-flex; align-items: center; gap: var(--pj-space-2); }
    i { box-sizing: border-box; width: 14px; height: 14px; border-radius: 3px; border: 2px solid var(--c); background: color-mix(in srgb, var(--c) 18%, var(--pj-surface)); }
    .k-PLOT { --c: var(--pj-navy); background: var(--pj-canvas); } .k-BUILDING { --c: var(--pj-svc-bpm); } .k-PARKING { --c: var(--pj-slate); border-width: 1px; } .k-EV { --c: var(--pj-done-ink); background: color-mix(in srgb, var(--c) 45%, var(--pj-surface)); border-width: 1px; }
    .k-RAIN { --c: var(--pj-plan-water); background: var(--c); } .k-SOLAR { --c: var(--pj-navy); border-style: dotted; background: none; }
    .k-FRONT, .k-ROAD, .k-EXIT { width: 18px; height: 0; border: 0; border-top: 5px solid var(--c); border-radius: 0; } .k-FRONT { --c: var(--pj-saffron); } .k-EXIT { --c: var(--pj-done-ink); } .k-ROAD { --c: var(--pj-slate); border-top: 3px dashed var(--c); }
    .bd-facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 11.5rem), 1fr)); gap: var(--pj-space-3) var(--pj-space-4); width: 100%; margin: 0; div { min-width: 0; } dt { color: var(--pj-slate); font-size: var(--pj-text-small); } dd { margin: 0; font-weight: var(--pj-weight-bold); color: var(--pj-navy); } }
    .bd-wait { margin: 0; color: var(--pj-slate); }
    @media print { svg { height: 300px; } path, i { print-color-adjust: exact; } }
  `,
})
export class BpmDrawingComponent {
  readonly drawing = input.required<BpmDrawing>();
  /** Offers the file itself. */
  readonly file = input(true);
  private bpm = inject(BpmService);
  private readonly read = signal<{ id: string; plan: BpmPlan } | null>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly lines = computed(() => measuredLines(this.drawing().measured));
  readonly picture = computed(() => { const d = this.drawing(), r = this.read(), plan = d.plan || (r?.id === d.id ? r.plan : null); return plan ? planPicture(plan) : null; });

  constructor() {
    // an application lists its drawings without their lines; those are read where one is shown
    let asked = '';
    effect(() => {
      const d = this.drawing();
      if (d.plan || asked === d.id) return;
      asked = d.id;
      this.bpm.get<BpmDrawing>(`/drawings/${d.id}`).subscribe({ next: (x) => this.read.set({ id: d.id, plan: x.plan! }), error: (e) => this.problem.set(errorText(e)) });
    });
  }

  save(): void {
    this.busy.set(true);
    this.bpm.drawingFile(`${this.drawing().id}/file`).subscribe({ next: (b) => { this.busy.set(false); saveBlob(b, this.drawing().fileName || 'plan.dxf'); }, error: (e) => { this.busy.set(false); this.problem.set(errorText(e)); } });
  }
}
