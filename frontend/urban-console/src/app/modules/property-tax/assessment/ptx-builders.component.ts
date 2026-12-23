import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { PtxAccess } from '../../../core/models/ptx.model';
import { BuilderProject, BuilderUnit } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, percent } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, PtxTagText, fact, placeFacts, ptxList } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { errorText } from '../ptx-utils';
import { BuilderFormComponent, UnitSaleComponent } from './dialogs/builder-forms.component';
import { floorName, sqft, sqyd } from './floor-words';

const tagOf = (p: BuilderProject): PtxTagText => (p.status === 'OPEN' ? { tone: 'pending', text: `${p.units - p.sold} unsold` } : { tone: 'done', text: 'All sold' });

/** Apartment projects: unsold flats are taxed in the builder's name, and each flat gets its own number when it is sold (SRS PTX-FR-003). */
@Component({
  selector: 'app-ptx-builders',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxListComponent, PtxOutcomeComponent, BuilderFormComponent, UnitSaleComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <app-ptx-list [list]="list" label="Apartment projects" one="project" many="projects" icon="ri-building-2-line" [columns]="columns" [choices]="choices" placeholder="Building, project, property or address"
      emptyText="Start one when a builder has flats still to sell." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (canManage) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Start a project</button> }
      <div panel>
        <h3 class="ptx-pay-sub">Flats</h3>
        @if (full(); as p) {
          <ul class="ptx-units">
            @for (u of p.unitList; track u.unitNo) {
              <li>
                <span><b>{{ u.unitNo }}</b><span class="ptx-cell-note">{{ floorName(u.floorNo) }}, {{ sqft(u.builtupSqft) }}, {{ pct(u.sharePercent) }} of the land</span></span>
                @if (u.status === 'SOLD') { <span class="ptx-units-sold">Sold<span class="ptx-cell-note">{{ u.upin }}</span></span> }
                @else if (canManage) { <button type="button" class="pj-btn pj-btn-secondary" (click)="sell(p, u)" [attr.aria-label]="'Record the sale of flat ' + u.unitNo">Record sale</button> }
                @else { <span class="ptx-muted">Unsold</span> }
              </li>
            }
          </ul>
        } @else { <p class="ptx-muted">Loading the flats…</p> }
      </div>
    </app-ptx-list>
    @if (adding()) { <app-builder-form [access]="access" (closed)="started($event)" /> }
    @if (selling(); as s) { <app-unit-sale [project]="s.project" [unit]="s.unit" (closed)="sold($event)" /> }
  `,
})
export class PtxBuildersComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  readonly tag = tagOf;
  readonly floorName = floorName;
  readonly sqft = sqft;
  readonly pct = (n: number) => percent(n);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly adding = signal(false);
  readonly full = signal<BuilderProject | null>(null);
  readonly selling = signal<{ project: BuilderProject; unit: BuilderUnit } | null>(null);
  readonly choices: PtxChoice[] = [{ key: 'status', label: 'State', options: [{ value: 'OPEN', label: 'Flats still to sell' }, { value: 'CLOSED', label: 'All sold' }] }];
  readonly list = ptxList<BuilderProject>(inject(PtxService), '/builder-projects', this.choices);
  readonly columns: PtxColumn<BuilderProject>[] = [
    { head: 'Building', text: (p) => p.name, sub: (p) => p.projectNo }, { head: 'Property', text: (p) => p.upin || '', sub: (p) => p.address || '', from: 'md' }, { head: 'Flats', text: (p) => String(p.units), num: true },
    { head: 'Sold', text: (p) => String(p.sold), num: true }, { head: 'Started', text: (p) => dateText(p.createdAt), from: 'lg' }, { head: 'State', tag: tagOf },
  ];

  ngOnInit(): void {
    const open = this.list.open.bind(this.list);
    this.list.open = (row) => {
      open(row);
      this.full.set(null);
      this.ptx.get<BuilderProject>(`/builder-projects/${encodeURIComponent(row.projectNo)}`).subscribe({
        next: (p) => { if (this.list.panelRow()?.projectNo === p.projectNo) this.full.set(p); },
        error: (e) => { this.list.closePanel(); this.outcome.set({ tone: 'error', text: errorText(e) }); },
      });
    };
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('builder.manage');
  }

  readonly heading = (p: BuilderProject): string => p.name;
  readonly facts = (p: BuilderProject): PjSummaryRow[] => [
    ...fact('Number', p.projectNo, true), ...placeFacts(p), ...fact('Land', sqyd(p.landSqyd)), ...fact('Shared area', sqft(p.commonSqft)), ...fact('Divided', p.shareRule === 'BY_AREA' ? 'By the size of each flat' : 'Equally'),
    ...fact('Flats', `${p.sold} of ${p.units} sold`), ...fact('Started', dateText(p.createdAt)),
  ];

  sell(project: BuilderProject, unit: BuilderUnit): void {
    this.list.closePanel();
    this.selling.set({ project, unit });
  }

  started(p: BuilderProject | null): void {
    this.adding.set(false);
    if (!p) return;
    this.outcome.set({ tone: 'ok', text: `${p.name} is started as ${p.projectNo}. Its ${p.units} flats are taxed in the builder’s name until each is sold.` });
    this.list.load();
  }

  sold(r: { newUpin: string; project: BuilderProject } | null): void {
    const unit = this.selling()?.unit.unitNo;
    this.selling.set(null);
    if (!r) return;
    this.outcome.set({ tone: 'ok', text: `Flat ${unit} is now property ${r.newUpin}, in the buyer’s name. ${r.project.units - r.project.sold} flats are left with the builder.` });
    this.list.load();
  }
}
