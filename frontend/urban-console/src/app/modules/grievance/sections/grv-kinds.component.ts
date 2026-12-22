import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvHandoffModule, GrvHandoffRule, GrvHandoffRules, GrvKind, GrvModule, GrvSubcategory } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { plural, priorityText } from '../grv-utils';
import { REQUEST_TYPES, limitText, requestTypeText, subNames, subNote } from '../kind-utils';
import { GrvHandoffEditComponent } from '../parts/grv-handoff-edit.component';
import { GrvKindEditComponent } from '../parts/grv-kind-edit.component';
import { GrvSubcategoryEditComponent } from '../parts/grv-subcategory-edit.component';

/**
 * Every kind of complaint the city takes (SRS GRV-FR-009): its sub-categories, what sort of request it is, its time limit, the module
 * that owns the work, who it moves up to and how it is proved. The grievance cell changes them here; nothing is in code.
 */
@Component({
  selector: 'app-grv-kinds',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, GrvKindEditComponent, GrvSubcategoryEditComponent, GrvHandoffEditComponent],
  templateUrl: './grv-kinds.component.html',
})
export class GrvKindsComponent implements OnInit {
  @Input() access!: GrvAccess;
  /** A rule changed: the lists the other screens use are read again. */
  readonly changed = output<void>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly types = REQUEST_TYPES;
  readonly plural = plural;
  readonly limitText = limitText;
  readonly typeText = requestTypeText;
  readonly subNames = subNames;
  readonly subNote = subNote;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly modules = signal<GrvModule[]>([]);
  /** What the side panel shows: the kind, its form, one sub-category's form, or the form for a new kind. */
  readonly mode = signal<'view' | 'edit' | 'sub' | 'hand'>('view');
  readonly sub = signal<GrvSubcategory | null>(null);
  readonly adding = signal(false);
  /** Where the work on the open kind goes (SRS GRV-FR-011). */
  readonly rules = signal<GrvHandoffRule[]>([]);
  /** Only some sub-categories go elsewhere: the rest stay with the department. */
  readonly someHere = computed(() => this.rules().every((r) => r.subcategoryCode));
  readonly handModules = signal<GrvHandoffModule[]>([]);

  readonly list = new PtxRegister<GrvKind>((q) => this.grv.get<Page<GrvKind>>('/taxonomy', q), { departmentCode: '', requestType: '', moduleCode: '' }, {
    departmentCode: (v) => this.i18n.name(this.access.departments.find((d) => d.code === v)) || v,
    requestType: (v) => requestTypeText(v),
    moduleCode: (v) => this.modules().find((m) => m.code === v)?.name || v,
  });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const k = this.list.panelRow();
    if (!k) return [];
    return [
      { label: 'Department', value: k.departmentEn },
      { label: 'Sort of request', value: requestTypeText(k.requestType) },
      { label: 'Time limit', value: `${limitText(k.slaHours)}, ${priorityText(k.defaultPriority).toLowerCase()} priority` },
      { label: 'Owned by', value: k.moduleName || 'Handled here' },
      { label: 'Moves up to', value: `${k.movesUpTo.join(', then ') || 'No one set'}${k.ownEscalation ? '' : ' (the department’s chain)'}` },
      { label: 'Proof', value: k.onSite ? 'Photos before and after, at the place' : 'A photo or scan of the result' },
      { label: 'Words', value: k.keywords.join(', ') || 'None: unsorted complaints come here' },
    ];
  });

  ngOnInit(): void {
    this.list.load();
    this.grv.get<GrvModule[]>('/taxonomy/modules').subscribe({ next: (m) => this.modules.set(m), error: () => this.modules.set([]) });
    if (this.canManage) this.grv.get<GrvHandoffModule[]>('/handoffs/options').subscribe({ next: (m) => this.handModules.set(m), error: () => this.handModules.set([]) });
  }

  get canManage(): boolean {
    return this.access.permissions.includes('settings.manage');
  }

  open(k: GrvKind): void {
    this.mode.set('view');
    this.sub.set(null);
    this.rules.set([]);
    this.list.open(k);
    this.grv.get<Page<GrvHandoffRules>>('/handoffs/rules', { search: k.code, limit: 100 }).subscribe({
      next: (p) => this.rules.set(p.items.find((x) => x.categoryCode === k.code)?.rules ?? []),
      error: () => this.notice.set({ tone: 'warn', text: 'Where this work goes could not be loaded.' }),
    });
  }

  handSaved(r: GrvHandoffRules): void {
    this.rules.set(r.rules);
    this.mode.set('view');
    this.notice.set({ tone: 'ok', text: `${r.nameEn}: saved. New complaints go there from now on.` });
  }

  editSub(s: GrvSubcategory | null): void {
    this.sub.set(s);
    this.mode.set('sub');
  }

  saved(k: GrvKind): void {
    this.notice.set({ tone: 'ok', text: `${k.nameEn}: saved. New complaints follow it from now on.` });
    this.list.panelRow.set(k);
    this.mode.set('view');
    this.list.load();
    this.changed.emit();
  }

  added(k: GrvKind): void {
    this.adding.set(false);
    this.notice.set({ tone: 'ok', text: `${k.nameEn} added. Open it to add its sub-categories.` });
    this.list.load();
    this.changed.emit();
  }
}
