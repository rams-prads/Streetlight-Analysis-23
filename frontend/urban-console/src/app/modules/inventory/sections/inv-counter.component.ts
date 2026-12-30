import { Component, OnInit, inject, input, output, signal, viewChild } from '@angular/core';
import { InvOptions, InvPage, InvRequestRow } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { dateText } from '../../../shared/format/pj-format';
import { TagComponent } from '../../../shared/ui';
import { InvScanComponent } from '../parts/inv-scan.component';
import { can, requestTag } from '../inv-utils';
import { InvListComponent } from './inv-list.component';

/** The storekeeper's counter (SRS INV-FR-008): scan, give what is ready, and the slips made so far. */
@Component({
  selector: 'app-inv-counter',
  standalone: true,
  imports: [InvListComponent, InvScanComponent, TagComponent],
  template: `
    @if (gives()) {
      <div class="inv-counter">
        <section class="uch-card"><app-inv-scan [big]="true" (found)="navigate.emit($event)" /><p class="ptx-muted">A request opens ready to give. A slip opens so that material can be taken back.</p></section>
        <section class="uch-card" aria-labelledby="ic-ready"><div class="uch-block-head"><h2 id="ic-ready">Ready to give</h2>@if (total() > ready().length) { <button type="button" class="pj-link" (click)="navigate.emit('requests?view=give')">All {{ total() }}</button> }</div>
          <ul class="uch-lines">@for (r of ready(); track r.requestNo) {
            <li><div><b>{{ r.jobTitle || r.items[0] }}</b><small>{{ r.items.join('; ') }}</small><small>{{ r.departmentName }}, needed {{ date(r.neededBy) }}</small></div>
              <div class="inv-ready-do">@if (r.late || r.urgent) { <pj-tag tone="problem">{{ r.late ? 'Late' : 'Urgent' }}</pj-tag> }<button type="button" class="pj-btn pj-btn-main" [attr.aria-label]="'Give for ' + (r.jobTitle || r.requestNo)" (click)="navigate.emit('requests/' + r.requestNo)">Give</button></div></li>
          } @empty { <li class="uch-none">{{ loaded() ? 'Nothing is waiting to be given.' : 'Looking…' }}</li> }</ul></section>
      </div>
    }
    <app-inv-list kind="slips" [o]="o()" (navigate)="navigate.emit($event)" />
  `,
})
export class InvCounterComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  readonly list = viewChild.required(InvListComponent);
  private api = inject(InvService);
  readonly ready = signal<InvRequestRow[]>([]);
  readonly total = signal(0);
  readonly loaded = signal(false);
  readonly date = dateText;
  readonly tag = requestTag;
  readonly gives = () => can(this.o(), 'stock.give');

  ngOnInit(): void {
    if (this.gives()) this.api.get<InvPage<InvRequestRow>>('/requests', { view: 'give', limit: 4 }).subscribe({ next: (p) => { this.ready.set(p.items); this.total.set(p.total); this.loaded.set(true); }, error: () => this.loaded.set(true) });
  }
}
