import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvAsset, GrvAssetType } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { MiniMapComponent, PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { printArea } from '../../property-tax/ptx-utils';
import { plural } from '../grv-utils';
import { GrvAssetEditComponent } from '../parts/grv-asset-edit.component';
import { GrvAssetTypeEditComponent } from '../parts/grv-asset-type-edit.component';
import { GrvQrLabelsComponent } from '../parts/grv-qr-labels.component';

/** Things with a QR code (SRS GRV-FR-007): the register, their labels to print, and the sorts with what can be reported about each. */
@Component({
  selector: 'app-grv-assets',
  standalone: true,
  imports: [...PJ_UI, IconComponent, MiniMapComponent, PtxOutcomeComponent, GrvAssetEditComponent, GrvAssetTypeEditComponent, GrvQrLabelsComponent],
  templateUrl: './grv-assets.component.html',
})
export class GrvAssetsComponent implements OnInit {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly plural = plural;
  readonly tab = signal<'things' | 'sorts'>('things');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly types = signal<GrvAssetType[]>([]);
  readonly typesFailed = signal(false);
  readonly editing = signal(false);
  readonly adding = signal(false);
  /** The sort being changed; null is a new one, undefined none. */
  readonly sort = signal<GrvAssetType | null | undefined>(undefined);
  /** Ticked for printing, kept while paging through the list. */
  readonly picked = signal<GrvAsset[]>([]);
  readonly states = [{ value: 'complaints', label: 'With open complaints' }, { value: 'active', label: 'In use' }, { value: 'retired', label: 'No longer in use' }];

  readonly list = new PtxRegister<GrvAsset>((q) => this.grv.get<Page<GrvAsset>>('/assets', q), { typeCode: '', wardId: '', state: '' }, {
    typeCode: (v) => this.types().find((t) => t.code === v)?.nameEn || v,
    wardId: (v) => wardText(this.access.wards, v),
    state: (v) => this.states.find((s) => s.value === v)?.label || v,
  });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.list.panelRow();
    if (!a) return [];
    return [
      { label: 'Code', value: a.code, mono: true },
      { label: 'What it is', value: a.typeEn },
      { label: 'Where', value: [a.address, `ward ${a.wardNumber} · ${a.wardName}`].filter(Boolean).join(', ') },
      { label: 'Complaints', value: a.allComplaints ? `${a.openComplaints} open, ${a.allComplaints} in all` : 'None so far' },
    ];
  });

  ngOnInit(): void {
    this.list.load();
    this.loadTypes();
  }

  loadTypes(): void {
    this.typesFailed.set(false);
    this.grv.get<GrvAssetType[]>('/assets/types').subscribe({ next: (t) => this.types.set(t), error: () => this.typesFailed.set(true) });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  /** The names of what can be reported about a sort. */
  kinds(t: GrvAssetType): string {
    const all = this.access.departments.flatMap((d) => d.categories);
    return t.categoryCodes.map((c) => this.i18n.name(all.find((x) => x.code === c)) || c).join(', ');
  }

  isPicked(a: GrvAsset): boolean {
    return this.picked().some((x) => x.id === a.id);
  }

  pick(a: GrvAsset): void {
    this.picked.update((p) => (p.some((x) => x.id === a.id) ? p.filter((x) => x.id !== a.id) : [...p, a]));
  }

  readonly pageAllPicked = computed(() => this.list.rows().length > 0 && this.list.rows().every((a) => this.picked().some((x) => x.id === a.id)));

  pickPage(): void {
    const rows = this.list.rows();
    const all = this.pageAllPicked();
    this.picked.update((p) => [...p.filter((x) => !rows.some((a) => a.id === x.id)), ...(all ? [] : rows)]);
  }

  print(): void {
    printArea();
  }

  open(a: GrvAsset): void {
    this.editing.set(false);
    this.list.open(a);
  }

  saved(a: GrvAsset, isNew: boolean): void {
    this.adding.set(false);
    this.editing.set(false);
    this.list.closePanel();
    this.notice.set({ tone: 'ok', text: isNew ? `${a.name} added as ${a.code}. Its label is ticked below, ready to print.` : `${a.code}: saved.` });
    this.picked.update((p) => [...p.filter((x) => x.id !== a.id), ...(isNew || p.some((x) => x.id === a.id) ? [a] : [])]);
    this.list.load();
  }

  sortSaved(t: GrvAssetType): void {
    this.sort.set(undefined);
    this.notice.set({ tone: 'ok', text: `${t.nameEn}: saved.` });
    this.loadTypes();
  }
}
