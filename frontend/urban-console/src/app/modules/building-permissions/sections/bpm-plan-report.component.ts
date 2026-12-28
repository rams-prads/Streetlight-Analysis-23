import { Component, computed, inject, input, output, signal, OnInit } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { BpmDrawingComponent } from '../parts/bpm-drawing.component';
import { BpmApplication, dateTimeText, errorText } from '../bpm-utils';

/** The plan check of an application, rule by rule, ready to print: what each rule asks, what is drawn, and whether it is met. */
@Component({
  selector: 'app-bpm-plan-report',
  standalone: true,
  imports: [...PJ_UI, IconComponent, BpmDrawingComponent],
  template: `
    @if (error()) { <pj-error-state [heading]="error()" (retry)="load()" /> }
    @else if (a(); as x) {
      <div class="pj-btn-row no-print fnc-cert-bar">
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back</button>
        <button type="button" class="pj-btn pj-btn-main" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button>
      </div>
      <article class="fnc-cert bpm-cert bpm-plan-report">
        <header class="fnc-cert-head"><span class="fnc-cert-seal"><app-icon name="ri-file-search-line" [size]="30"></app-icon></span>
          <div><p class="fnc-cert-org">{{ frame.cityName() }}, Town Planning Section</p><h1>Plan check report</h1><p class="fnc-cert-kind">{{ failed() ? failed() + ' of ' + rules().length + ' rules not met' : 'All ' + rules().length + ' rules met' }}</p></div></header>
        <div class="bpm-report-body">
          <dl class="fnc-cert-facts">
            <div><dt>Application</dt><dd class="pj-mono">{{ x.appNo }}</dd></div><div><dt>Site</dt><dd>{{ x.projectName }}<br />{{ x.address }}</dd></div>
            <div><dt>Building</dt><dd>{{ x.useEn }}, {{ x.zoneEn.toLowerCase() }} zone, {{ x.roadWidthM }} m road</dd></div>
            @if (drawing(); as d) { <div><dt>Drawing</dt><dd>{{ d.fileName || 'Without a name' }}, sent by {{ d.addedBy }} on {{ when(d.addedAt) }}</dd></div> }
            @if (x.architectName) { <div><dt>Architect</dt><dd>{{ x.architectName }}{{ x.architectLicence ? ', ' + x.architectLicence : '' }}</dd></div> }
          </dl>
          @if (drawing(); as d) { <app-bpm-drawing [drawing]="d" [file]="false" /> }
          <table class="pj-table"><caption class="pj-sr-only">Each rule against the plan</caption><thead><tr><th scope="col">Rule</th><th scope="col">What it asks</th><th scope="col">On the plan</th><th scope="col">Result</th></tr></thead>
            <tbody>@for (r of rules(); track r.code) { <tr [class.no]="!r.ok"><td>{{ r.en }}</td><td>{{ r.required }}</td><td>{{ r.proposed }}</td><td><span class="bpm-met"><app-icon [name]="r.ok ? 'ri-checkbox-circle-fill' : 'ri-close-circle-fill'" [size]="18"></app-icon> {{ r.ok ? 'Met' : 'Not met' }}</span></td></tr> }</tbody></table>
        </div>
        <footer class="fnc-cert-foot"><p>{{ drawing() ? 'Measured from the drawing by the system.' : 'Checked from the sizes given on the form.' }} It is not a permission: the town planning officer decides after the site visit.</p></footer>
      </article>
    } @else { <pj-skeleton shape="block" height="480px" /> }
  `,
})
export class BpmPlanReportComponent implements OnInit {
  readonly appNo = input.required<string>();
  readonly back = output<void>();
  readonly frame = inject(FrameContextService);
  private bpm = inject(BpmService);
  readonly a = signal<BpmApplication | null>(null);
  readonly error = signal('');
  readonly when = dateTimeText;
  readonly drawing = computed(() => this.a()?.drawings?.[0] ?? null);
  readonly rules = computed(() => this.a()?.scrutiny ?? []);
  readonly failed = computed(() => this.rules().filter((r) => !r.ok).length);

  ngOnInit(): void { this.load(); }

  load(): void {
    this.error.set('');
    this.bpm.get<BpmApplication>(`/applications/${encodeURIComponent(this.appNo())}`).subscribe({ next: (a) => this.a.set(a), error: (e) => this.error.set(errorText(e)) });
  }

  print(): void { window.print(); }
}
