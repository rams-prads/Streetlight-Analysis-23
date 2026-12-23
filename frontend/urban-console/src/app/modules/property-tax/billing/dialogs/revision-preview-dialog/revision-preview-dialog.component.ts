import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { RateTable } from '../../../../../core/models/ptx.model';
import { RevisionPreview } from '../../../../../core/models/ptx-more.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { dateText, moneyExact, moneyShort, percent, plural } from '../../../../../shared/format/pj-format';
import { PJ_UI } from '../../../../../shared/ui';
import { PtxDialogComponent } from '../../../shared/ptx-dialog.component';
import { errorText } from '../../../ptx-utils';

/** What a rate table would do to the city's tax, ward by ward, before anybody's bill changes (SRS PTX-FR-009). */
@Component({
  selector: 'app-revision-preview-dialog',
  standalone: true,
  imports: [...PJ_UI, PtxDialogComponent],
  template: `
    <app-ptx-dialog [heading]="'What version ' + table().version + ' would change'" saveText="" (closed)="closed.emit()">
      @if (failed()) { <pj-error-state heading="We could not work this out" safeText="" [todo]="failed()" (retry)="load()" /> }
      @else if (data()) {
        @let d = data()!;
        <p class="ptx-panel-note">Nothing has changed yet. These are the yearly taxes if every property were revised from {{ date(d.effectiveFrom) }}.</p>
        <div class="ptx-figures">
          <pj-figure label="Tax a year now" [value]="short(d.now)" [exact]="exact(d.now)" />
          <pj-figure label="After the revision" [value]="short(d.after)" [exact]="exact(d.after)" />
          <pj-figure label="Change" [value]="d.now ? change(d.now, d.after) : '–'" />
          <pj-figure label="Held at the limit" [value]="count(d.limited, 'property', 'properties')" />
        </div>
        <div class="pj-table-wrap"><table class="pj-table"><caption>By ward</caption>
          <thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">Properties</th><th scope="col" class="pj-num">Now</th><th scope="col" class="pj-num">After</th><th scope="col" class="pj-num">Change</th></tr></thead>
          <tbody>@for (w of d.wards; track w.wardNumber) { <tr><td>{{ w.wardNumber }} · {{ w.wardName }}</td><td class="pj-num">{{ w.properties }}</td><td class="pj-num">{{ exact(w.now) }}</td><td class="pj-num">{{ exact(w.after) }}</td><td class="pj-num">{{ w.now ? change(w.now, w.after) : '–' }}</td></tr> }
            @empty { <tr><td colspan="5">No property has a tax to revise.</td></tr> }</tbody></table></div>
        @if (d.largest.length) {
          <div class="pj-table-wrap"><table class="pj-table"><caption>The largest changes</caption>
            <thead><tr><th scope="col">Property</th><th scope="col" class="pj-num">Now</th><th scope="col" class="pj-num">After</th></tr></thead>
            <tbody>@for (x of d.largest; track x.upin) { <tr><td>{{ x.upin }}<span class="ptx-cell-note">Ward {{ x.wardNumber }}, {{ x.address }}</span></td><td class="pj-num">{{ exact(x.now) }}</td><td class="pj-num">{{ exact(x.after) }}@if (x.limited) { <span class="ptx-cell-note">At the limit</span> }</td></tr> }</tbody></table></div>
        }
        @if (d.problemCount) {
          <h3 class="ptx-pay-sub">{{ count(d.problemCount, 'property', 'properties') }} could not be worked out</h3>
          <ul class="ptx-units ptx-scroll-box">@for (p of d.problems; track p.upin) { <li><span><b>{{ p.upin }}</b><span class="ptx-cell-note">{{ p.reason }}</span></span></li> }</ul>
        }
      } @else { <p class="ptx-muted" role="status">Working it out for every property…</p> }
    </app-ptx-dialog>
  `,
})
export class RevisionPreviewDialogComponent implements OnInit {
  readonly table = input.required<RateTable>();
  readonly closed = output<void>();
  private ptx = inject(PtxService);
  readonly data = signal<RevisionPreview | null>(null);
  readonly failed = signal('');
  readonly exact = moneyExact;
  readonly short = moneyShort;
  readonly date = dateText;
  readonly count = plural;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.data.set(null);
    this.ptx.post<RevisionPreview>('/revision/preview', { rateTableId: this.table().id }).subscribe({ next: (d) => this.data.set(d), error: (e) => this.failed.set(errorText(e)) });
  }

  change(now: number, after: number): string {
    const pct = ((after - now) / now) * 100;
    return `${pct > 0 ? '+' : ''}${percent(Math.round(pct * 10) / 10)}`;
  }
}
