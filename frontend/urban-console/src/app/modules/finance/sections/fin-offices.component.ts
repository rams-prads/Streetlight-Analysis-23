import { Component, OnInit, computed, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { PjPage, PjRegister, PjSummaryRow, SkeletonComponent, SummaryListComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinOfficeFormComponent } from '../dialogs/office-form/fin-office-form.component';
import { FinCodeRules, FinOffice, wardsText, withOthersText } from '../offices/fin-offices';
import { FinCodeListComponent } from './fin-code-list.component';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const ASKED = { OFF: 'Not used', OPTIONAL: 'May be given', REQUIRED: 'Must be given on income and spending' };

/** Offices that keep their own accounts, functionaries, and which codes a voucher must carry (FIN-FR-001). */
@Component({
  selector: 'app-fin-offices',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, SummaryListComponent, SkeletonComponent, FinTableComponent, FinTabsComponent, FinCodeListComponent, FinPanelsComponent,
    FinOfficeFormComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of offices and codes" />
      @if (can('masters.manage')) {
        <div class="pj-btn-row">
          @if (tab() === 'offices') {
            <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="fromZones()">Make one for each zone</button>
            <button type="button" class="pj-btn pj-btn-main" (click)="edit(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add an office</button>
          }
          @if (tab() === 'rules' && rules()) { <button type="button" class="pj-btn pj-btn-main" (click)="changeRules()">Change the rules</button> }
        </div>
      }
    </div>
    @if (tab() === 'offices') {
      @if (rules(); as r) { <p class="fo-lead">{{ lead() }}</p> }
      <app-fin-table [register]="list" [columns]="columns" label="Offices" placeholder="Name or code" one="office" many="offices" icon="ri-community-line" [clickable]="can('masters.manage')"
        emptyHeading="The city keeps one set of books" emptyText="Add the head office and then the zone offices, and each can have accounts of its own." (chosen)="edit($event)" />
    } @else if (tab() === 'people') {
      <app-fin-code-list path="/functionaries" noun="functionary" heading="Functionaries" about="The officers who answer for money earned or spent" [canManage]="can('masters.manage')" />
    } @else {
      <section class="ptx-home-panel fin-pad fin-narrow" aria-label="Codes on vouchers">
        @if (rules()) { <pj-summary-list [rows]="ruleRows()" /> } @else { <pj-skeleton shape="block" height="8rem" /> }
      </section>
    }
    <app-fin-office-form [open]="officeOpen()" [office]="editing()" (closed)="officeOpen.set(false)" (saved)="officeSaved($event)" />
    <app-fin-panels [screen]="this" />
  `,
})
export class FinOfficesComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'offices', label: 'Offices' }, { id: 'people', label: 'Functionaries' }, { id: 'rules', label: 'Codes on vouchers' }];
  readonly tab = signal('offices');
  readonly rules = signal<FinCodeRules | null>(null);
  readonly atHead = signal(0);
  readonly busy = signal(false);
  readonly editing = signal<FinOffice | null>(null);
  readonly officeOpen = signal(false);
  readonly list = new PjRegister<FinOffice>((q) => this.fin.get<PjPage<FinOffice> & { wardsAtHead: number }>('/offices', q).pipe(tap((p) => this.atHead.set(p.wardsAtHead))), {});
  readonly columns: FinColumn[] = [
    { head: 'Office', text: (o) => o.name, sub: (o) => o.code },
    { head: 'Wards', hide: 'md', text: (o) => (o.isHead ? (this.atHead() ? `${plural(this.atHead(), 'ward')} no other office has` : 'None: every ward has a zone office') : wardsText(o.wards) || 'None yet') },
    { head: 'Cash and bank accounts', hide: 'lg', text: (o) => (o.isHead ? 'All the others' : o.accounts.map((a: any) => a.name).join(', ') || 'Head office banks for it') },
    { head: 'With the other offices', num: true, text: (o) => withOthersText(o.withOthers) },
    { head: 'Status', tag: (o) => (o.isActive ? { tone: 'done', text: 'In use' } : { tone: 'neutral', text: 'Closed' }) },
  ];
  readonly lead = computed(() => {
    const r = this.rules();
    if (!r) return '';
    if (r.officesFrom) return `Offices have kept their own accounts since ${this.date(r.officesFrom)}. An entry goes to the office that keeps the bank account, or else the office of its ward.`;
    return this.list.total() ? 'These offices do not keep accounts yet. Give the date they begin, under Codes on vouchers.' : '';
  });
  readonly ruleRows = computed<PjSummaryRow[]>(() => {
    const r = this.rules()!;
    return [
      { label: 'Account and function', value: 'Always given' },
      { label: 'Functionary', value: ASKED[r.functionary] },
      { label: 'Ward', value: ASKED[r.ward] },
      { label: 'Fund', value: 'Always given' },
      { label: 'Offices keep their own accounts', value: r.officesFrom ? `Since ${this.date(r.officesFrom)}` : 'No, the city keeps one set of books' },
    ];
  });

  ngOnInit(): void {
    this.refresh();
  }

  refresh(): void {
    this.list.load();
    this.fin.codeRules().subscribe({ next: (r) => this.rules.set(r), error: (e) => this.failed(e) });
  }

  edit(o: FinOffice | null): void {
    this.outcome.set(null);
    this.editing.set(o);
    this.officeOpen.set(true);
  }

  officeSaved(o: FinOffice): void {
    this.officeOpen.set(false);
    this.saved(`${o.name} is saved.`);
  }

  fromZones(): void {
    this.busy.set(true);
    this.post('/offices/from-zones').subscribe({
      next: (r: any) => {
        this.busy.set(false);
        this.saved(`${plural(r.made, 'office')} added, each with the wards of its zone.`);
      },
      error: (e) => {
        this.busy.set(false);
        this.failed(e);
      },
    });
  }

  changeRules(): void {
    const r = this.rules()!;
    const choices = (off: boolean) => [...(off ? [{ value: 'OFF', label: ASKED.OFF }] : []), { value: 'OPTIONAL', label: ASKED.OPTIONAL }, { value: 'REQUIRED', label: ASKED.REQUIRED }];
    this.openForm({
      heading: 'Codes on vouchers', submit: 'Save',
      note: r.used ? `Offices have kept accounts since ${this.date(r.officesFrom)} and already have entries, so that date stays.` : 'These apply to vouchers entered from now on.',
      fields: [
        { key: 'functionary', label: 'Functionary', type: 'select', options: choices(true) }, { key: 'ward', label: 'Ward', type: 'select', options: choices(false) },
        ...(r.used ? [] : [{ key: 'officesFrom', label: 'Offices keep their own accounts from', type: 'date' as const, optional: true, hint: 'Best on the first day of a financial year. Blank: one set of books' }]),
      ],
      values: { functionary: r.functionary, ward: r.ward, officesFrom: r.officesFrom },
      send: (v) => this.put('/code-rules', { officesFrom: r.officesFrom, ...v }), done: () => 'The rules are saved.',
    });
  }
}
