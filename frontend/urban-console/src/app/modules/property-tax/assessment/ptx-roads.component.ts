import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { RoadFact } from '../../../core/models/ptx-more.model';
import { DialogService } from '../../../core/services/dialog.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact, plural } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList, wardChoice } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { RoadFormComponent } from './dialogs/road-form.component';
import { feet } from './floor-words';

interface Revised {
  results: { upin: string; result: 'REVISED' | 'RECORDED' | 'NOTHING_TO_CHANGE'; was?: number; now?: number }[];
  revised: number;
}

const tagOf = (r: RoadFact): PtxTagText => (r.state === 'PROPOSED' ? { tone: 'pending', text: 'Different' } : { tone: 'done', text: 'In use' });

/** The road in front of each property as the map or an officer measured it, and where the tax uses something else (SRS PTX-FR-006, 034). */
@Component({
  selector: 'app-ptx-roads',
  standalone: true,
  imports: [IconComponent, PtxListComponent, PtxOutcomeComponent, RoadFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Roads" one="property" many="properties" icon="ri-road-map-line" [columns]="columns" [choices]="choices" placeholder="Road, property or address"
      emptyHeading="No roads read yet" emptyText="Read the map to find the road in front of each property." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-secondary" [disabled]="reading()" [attr.aria-busy]="reading()" (click)="read()"><app-icon name="ri-map-2-line" [size]="18"></app-icon> Read the map again</button> }
      @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-secondary" (click)="form.set({ row: null })">Measured on site</button> }
      @if (canRevise && list.filters()['different']) { <button listBar type="button" class="pj-btn pj-btn-main" [disabled]="!list.rows().length || reading()" (click)="use(list.rows())">Use these {{ list.rows().length }}</button> }
      <ng-container panelFoot>
        @if (canRevise && list.panelRow()?.state === 'PROPOSED') { <button type="button" class="pj-btn pj-btn-main" (click)="use([list.panelRow()!])">Use this road</button> }
        @if (canManage) { <button type="button" class="pj-btn pj-btn-secondary" (click)="measure()">Measured on site</button> }
      </ng-container>
    </app-ptx-list>
    @if (form(); as f) { <app-road-form [row]="f.row" (closed)="measured($event)" /> }
  `,
})
export class PtxRoadsComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  private i18n = inject(PtxI18nService);
  readonly tag = tagOf;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly reading = signal(false);
  readonly form = signal<{ row: RoadFact | null } | null>(null);
  choices: PtxChoice[] = [];
  list!: ReturnType<typeof ptxList<RoadFact>>;
  readonly columns: PtxColumn<RoadFact>[] = [
    { head: 'Property', text: (r) => r.upin || '', sub: (r) => r.address || '' }, { head: 'Road', text: (r) => r.roadName || 'No name', sub: (r) => (r.corner ? 'Corner plot' : '') },
    { head: 'Width', text: (r) => `${r.approximate ? 'About ' : ''}${feet(r.widthFt)}`, num: true }, { head: 'The tax uses', text: (r) => this.used(r), from: 'md' }, { head: 'From', text: (r) => (r.source === 'MAP' ? 'The map' : 'An officer'), from: 'lg' }, { head: 'State', tag: tagOf },
  ];

  ngOnInit(): void {
    this.choices = [{ key: 'different', label: 'Compared with the tax', options: [{ value: 'true', label: 'Different' }] }, wardChoice(this.access)];
    this.list = ptxList<RoadFact>(this.ptx, '/roads', this.choices);
    // from a property's record: only that property's road
    this.list.search.set(this.route.snapshot.queryParamMap.get('upin') || '');
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('road.manage');
  }

  get canRevise(): boolean {
    return this.access.permissions.includes('road.revise');
  }

  private roadClass(code: string | null): string {
    return code ? this.i18n.name(this.access.codes.ROAD_CLASS?.find((c) => c.code === code), code) : '';
  }

  used(r: RoadFact): string {
    if (r.state === 'IN_USE') return `${feet(r.widthFt)}${r.corner ? ', corner' : ''}`;
    return r.usedWidthFt !== null ? `${feet(r.usedWidthFt)}${r.usedCorner ? ', corner' : ''}` : this.roadClass(r.registerClass) || 'No road on record';
  }

  readonly heading = (r: RoadFact): string => r.roadName || r.upin || '';
  readonly facts = (r: RoadFact): PjSummaryRow[] => [
    ...placeFacts(r), ...fact('Width', `${r.approximate ? 'About ' : ''}${feet(r.widthFt)}`), ...fact('Road class', this.roadClass(r.roadClass)), ...fact('Corner plot', r.corner ? `Yes${r.secondRoad ? `, with ${r.secondRoad}` : ''}` : 'No'),
    ...fact('Frontage', feet(r.frontageFt)), ...fact('Main road', r.mainRoadM === null ? '' : `${Math.round(r.mainRoadM)} m away`), ...fact('The tax uses', this.used(r)),
    ...fact('Found from', r.source === 'MAP' ? 'The map' : `Measured by ${r.recordedBy}`), ...fact('How', r.reason), ...fact('Recorded', dateText(r.recordedAt)), ...fact('Used from', r.appliesFrom ? dateText(r.appliesFrom) : ''),
  ];

  read(): void {
    this.reading.set(true);
    this.ptx.post<{ checked: number; noRoad: number; different: number }>('/roads/derive', { wardIds: this.list.filters()['wardId'] ? [this.list.filters()['wardId']] : [] }).subscribe({
      next: (r) => {
        this.reading.set(false);
        this.outcome.set({ tone: 'ok', text: `The map was read for ${plural(r.checked, 'property', 'properties')}. ${r.different ? `${r.different} differ from what the tax uses.` : 'All match what the tax uses.'}${r.noRoad ? ` ${r.noRoad} have no road on the map nearby.` : ''}` });
        this.list.load();
      },
      error: (e) => { this.reading.set(false); this.outcome.set({ tone: 'error', text: `The map was not read: ${errorText(e)}` }); },
    });
  }

  measure(): void {
    this.form.set({ row: this.list.panelRow() });
    this.list.closePanel();
  }

  measured(r: RoadFact | null): void {
    this.form.set(null);
    if (!r) return;
    this.outcome.set({ tone: 'ok', text: r.state === 'PROPOSED' ? `${r.upin}: ${feet(r.widthFt)} is recorded. It counts in the tax once a revenue officer uses it.` : `${r.upin}: ${feet(r.widthFt)} is recorded. It matches what the tax uses.` });
    this.list.load();
  }

  async use(rows: RoadFact[]): Promise<void> {
    this.list.closePanel();
    const reason = await this.dialog.prompt({ title: rows.length === 1 ? `Use this road for ${rows[0].upin}?` : `Use these roads for ${plural(rows.length, 'property', 'properties')}?`,
      message: 'The tax is worked out again from this half-year. An owner whose tax changes gets a notice with both figures.', inputLabel: 'Why the road changed', required: true });
    if (!reason) return;
    this.reading.set(true);
    this.ptx.post<Revised>('/roads/revise', { upins: rows.map((r) => r.upin), reason }).subscribe({
      next: (r) => {
        this.reading.set(false);
        const one = r.results.length === 1 ? r.results[0] : null;
        this.outcome.set({ tone: 'ok', text: one?.result === 'REVISED' ? `${one.upin}: the yearly tax changes from ${moneyExact(one.was)} to ${moneyExact(one.now)}.` : `${plural(r.results.length, 'road')} now in use. ${r.revised ? `The tax changed for ${r.revised}.` : 'No tax changed.'}` });
        this.list.load();
      },
      error: (e) => { this.reading.set(false); this.outcome.set({ tone: 'error', text: `Not changed: ${errorText(e)}` }); },
    });
  }
}
