import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { PtxAccess } from '../../../core/models/ptx.model';
import { CutoverCheck, CutoverFigures } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact, plural } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxColumn, PtxListComponent, PtxTagText, fact, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { CutoverFormComponent } from './dialogs/cutover-form.component';

const tagOf = (c: CutoverCheck): PtxTagText => (c.status === 'SIGNED_OFF' ? { tone: 'done', text: 'Signed off' } : { tone: 'pending', text: 'Not signed' });

/** The old system's ward totals beside what was loaded, signed off by a second officer before the switch (SRS PTX-FR-035). */
@Component({
  selector: 'app-ptx-cutover',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxListComponent, PtxOutcomeComponent, CutoverFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (shown(); as c) {
      <button type="button" class="pj-btn pj-btn-tertiary ptx-back-link" (click)="shown.set(null)"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back to the checks</button>
      <section class="ptx-card" aria-label="Cut-over check">
        <div class="ptx-card-head">
          <div><h2>{{ c.source }}, {{ date(c.asOf) }}</h2><p class="ptx-muted">{{ c.checkNo }}. {{ c.differences ? count(c.differences, 'ward') + ' of ' + c.wards + ' differ.' : 'All ' + c.wards + ' wards agree.' }}</p></div>
          @if (c.status === 'OPEN' && c.canSign) { <button type="button" class="pj-btn pj-btn-main" (click)="sign(c)">Sign it off</button> }
          @else { <pj-tag [tone]="tag(c).tone">{{ tag(c).text }}</pj-tag> }
        </div>
        @if (c.signedBy) { <p class="ptx-panel-note">Signed by {{ c.signedBy }} on {{ date(c.signedAt) }}. {{ c.signNote }}</p> }
        <div class="pj-table-wrap">
          <table class="pj-table">
            <caption class="pj-sr-only">Totals by ward, the old system beside this one</caption>
            <thead><tr><th scope="col">Ward</th>@for (k of figures; track k.key) { <th scope="col" class="pj-num">{{ k.label }}<span class="ptx-cell-note">Old, then loaded</span></th> }</tr></thead>
            <tbody>
              @for (r of c.rows; track r.wardNumber) {
                <tr><td>{{ r.wardNumber }} · {{ r.wardName }}</td>
                  @for (k of figures; track k.key) { <td class="pj-num" [class.ptx-differs]="r.differs.includes(k.key)">{{ show(r.source, k.key) }}<span class="ptx-cell-note">{{ show(r.loaded, k.key) + (r.differs.includes(k.key) ? ', differs' : '') }}</span></td> }</tr>
              }
            </tbody>
            @if (c.totals; as t) {
              <tfoot><tr><th scope="row">All wards</th>@for (k of figures; track k.key) { <td class="pj-num"><b>{{ show(t.source, k.key) }}</b><span class="ptx-cell-note">{{ show(t.loaded, k.key) }}</span></td> }</tr></tfoot>
            }
          </table>
        </div>
      </section>
    } @else {
      <app-ptx-list [list]="list" label="Cut-over checks" one="check" many="checks" icon="ri-file-shield-2-line" [columns]="columns" placeholder="Check or old system"
        emptyText="Compare the old system’s totals with what was loaded, before the city switches over." [heading]="heading" [panelTag]="tag" [facts]="facts">
        @if (can('migration.run')) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Compare totals</button> }
        <ng-container panelFoot><button type="button" class="pj-btn pj-btn-main" (click)="open(list.panelRow()!.checkNo)">See every ward</button></ng-container>
      </app-ptx-list>
    }
    @if (adding()) { <app-cutover-form (closed)="made($event)" /> }
  `,
})
export class PtxCutoverComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  readonly tag = tagOf;
  readonly date = dateText;
  readonly count = plural;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly adding = signal(false);
  readonly shown = signal<CutoverCheck | null>(null);
  readonly list = ptxList<CutoverCheck>(inject(PtxService), '/migration/cutover-checks');
  readonly figures: { key: keyof CutoverFigures; label: string }[] = [
    { key: 'assessments', label: 'Assessments' }, { key: 'annualDemand', label: 'Yearly demand' }, { key: 'arrears', label: 'Arrears' }, { key: 'collection', label: 'Collection' },
  ];
  readonly columns: PtxColumn<CutoverCheck>[] = [
    { head: 'Compared with', text: (c) => c.source, sub: (c) => c.checkNo }, { head: 'Totals as on', text: (c) => dateText(c.asOf) }, { head: 'Wards', text: (c) => String(c.wards), num: true, from: 'md' },
    { head: 'Wards that differ', text: (c) => String(c.differences), num: true }, { head: 'State', tag: tagOf },
  ];

  ngOnInit(): void {
    this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  show(f: CutoverFigures, key: keyof CutoverFigures): string {
    return key === 'assessments' ? Number(f[key]).toLocaleString('en-IN') : moneyExact(f[key]);
  }

  readonly heading = (c: CutoverCheck): string => c.source;
  readonly facts = (c: CutoverCheck): PjSummaryRow[] => [
    ...fact('Number', c.checkNo, true), ...fact('Totals as on', dateText(c.asOf)), ...fact('Wards', c.wards), ...fact('Wards that differ', c.differences), ...fact('Prepared', `${dateText(c.createdAt)}, by ${c.createdBy}`),
    ...fact('Signed', c.signedAt ? `${dateText(c.signedAt)}, by ${c.signedBy}` : ''), ...fact('Note', c.signNote),
  ];

  open(no: string): void {
    this.list.closePanel();
    this.ptx.get<CutoverCheck>(`/migration/cutover-checks/${encodeURIComponent(no)}`).subscribe({ next: (c) => this.shown.set(c), error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }) });
  }

  made(c: CutoverCheck | null): void {
    this.adding.set(false);
    if (!c) return;
    this.outcome.set({ tone: 'ok', text: `${c.checkNo} is ready. ${c.differences ? `${plural(c.differences, 'ward')} differ.` : 'All wards agree.'} A different officer signs it off.` });
    this.list.load();
    this.open(c.checkNo);
  }

  async sign(c: CutoverCheck): Promise<void> {
    const note = await this.dialog.prompt({ title: 'Sign off this check?', message: c.differences ? 'Some wards differ. Explain the difference in 20 letters or more.' : 'You confirm that the loaded records match the old system.', inputLabel: 'Note', required: true });
    if (!note) return;
    this.ptx.post<CutoverCheck>(`/migration/cutover-checks/${encodeURIComponent(c.checkNo)}/sign`, { note }).subscribe({
      next: () => { this.outcome.set({ tone: 'ok', text: `${c.checkNo} is signed off.` }); this.list.load(); this.open(c.checkNo); },
      error: (e) => this.outcome.set({ tone: 'error', text: `Not signed: ${errorText(e)}` }),
    });
  }
}
