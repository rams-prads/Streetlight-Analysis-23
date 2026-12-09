import { Component, OnInit } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { PjTone } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';

const STATUS: Record<string, { tone: PjTone; text: string }> = {
  PROPOSED: { tone: 'info', text: 'Proposed' }, WAITING: { tone: 'pending', text: 'Issue waiting for approval' },
  OUTSTANDING: { tone: 'done', text: 'Outstanding' }, REDEEMED: { tone: 'neutral', text: 'Redeemed' }, DROPPED: { tone: 'neutral', text: 'Dropped' },
};

/** Municipal bonds (FIN-F29): approvals and issue, use of the money, the escrow, servicing, the calendar and the incentive. */
@Component({
  selector: 'app-fin-bonds',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (can('bonds.manage')) {
      <div class="fin-switches"><span></span><button type="button" class="pj-btn pj-btn-main" (click)="propose()"><app-icon name="ri-add-line" [size]="18"></app-icon> Propose a bond</button></div>
    }
    <app-fin-table [register]="list" [columns]="columns" label="Municipal bonds" placeholder="Number, name, ISIN or trustee" one="bond" many="bonds" icon="ri-stock-line"
      emptyHeading="No bonds" emptyText="A bond starts as a proposal and is issued after the Council and the State approve it." (chosen)="openRecord('/bonds/' + $event.id)" />
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinBondsComponent extends FinRegisterScreen implements OnInit {
  readonly list = this.register('/bonds');
  readonly columns: FinColumn[] = [
    { head: 'Bond', text: (b) => b.name, sub: (b) => `${b.bondNo} · ${b.couponRate}% · ${plural(b.tenorYears, 'year')}${b.green ? ' · green' : ''}` },
    { head: 'Amount', num: true, hide: 'md', text: (b) => this.money(b.amount) },
    { head: 'Outstanding', num: true, text: (b) => this.money(b.outstanding) },
    { head: 'Next due', hide: 'lg', text: (b) => (b.nextDue ? this.date(b.nextDue) : '—') },
    { head: 'Status', tag: (b) => (b.overdue ? { tone: 'problem', text: `${b.overdue} overdue` } : STATUS[b.status]) },
  ];

  ngOnInit(): void {
    this.loadChoices();
    this.list.load();
  }

  refresh(): void {
    this.list.load();
  }

  propose(): void {
    const bank = (key: string, label: string) => ({ key, label, type: 'select' as const, options: this.banks() });
    const fields = () => [
      { key: 'name', label: 'Name of the bond' }, { key: 'purpose', label: 'What the money is for', type: 'textarea' as const },
      { key: 'green', label: 'Green bond', type: 'checkbox' as const },
      { key: 'amount', label: 'Amount (₹)', type: 'number' as const }, { key: 'couponRate', label: 'Interest a year (%)', type: 'number' as const },
      { key: 'tenorYears', label: 'Term in years', type: 'number' as const },
      { key: 'couponMonths', label: 'Interest paid every', type: 'select' as const, options: [{ value: '3', label: 'Quarter' }, { value: '6', label: 'Half year' }, { value: '12', label: 'Year' }] },
      { key: 'redemptionInstalments', label: 'Repaid on the last how many interest dates', type: 'number' as const, hint: '1 to repay it all at the end' },
      { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() },
      { key: 'liabilityHeadId', label: 'Bonds are owed in', type: 'head' as const, query: { headType: 'LIABILITY' } },
      { key: 'interestHeadId', label: 'Interest expense account', type: 'head' as const, query: { headType: 'EXPENSE' } },
      bank('proceedsBankId', 'Money raised is received in'), bank('operatingBankId', 'Pledged collections arrive in'), bank('escrowBankId', 'Escrow account'),
      bank('interestBankId', 'Interest payment account'), bank('reserveBankId', 'Debt service reserve account'), bank('sinkingBankId', 'Sinking fund account'),
      { key: 'reserveRequired', label: 'Reserve to be kept (₹)', type: 'number' as const },
      { key: 'pledgedModules', label: 'Revenue pledged', type: 'select' as const, options: [{ value: 'PTX', label: 'Property tax' }, { value: 'WTR', label: 'Water charges' }, { value: 'PTX,WTR', label: 'Property tax and water charges' }] },
      { key: 'routeCollections', label: 'The escrow moves pledged collections from the account they arrive in', type: 'checkbox' as const },
      { key: 'coverageMinimum', label: 'Pledged revenue must cover debt service (times)', type: 'number' as const },
      { key: 'trustee', label: 'Trustee' }, { key: 'merchantBanker', label: 'Merchant banker', optional: true }, { key: 'exchange', label: 'Exchange', optional: true },
    ];
    this.openForm({
      heading: 'Propose a bond', submit: 'Record the proposal', note: 'The escrow, interest, reserve and sinking fund accounts are four accounts of their own, in one fund.',
      get fields() { return fields(); },
      values: { couponMonths: '6', redemptionInstalments: 1, routeCollections: true, coverageMinimum: 1.25 },
      send: (v) => this.post('/bonds', { ...v, couponMonths: Number(v['couponMonths']) }), done: (b: any) => `${b.bondNo} is recorded as a proposal.`,
    });
  }

  readonly describe = (b: any): FinRecord => {
    const e = b.escrow;
    return {
      heading: b.bondNo,
      tag: b.overdue ? { tone: 'problem', text: `${b.overdue} overdue` } : STATUS[b.status],
      warnings: [
        ...(e?.reserveShort ? [`The debt service reserve is short by ${this.money(e.reserveShort)}.`] : []),
        ...(e && e.coverageMet === false ? [`Pledged revenue covers debt service ${e.coverage} times; the covenant asks for ${e.coverageMinimum}.`] : []),
      ],
      rows: [
        { label: 'Bond', value: b.name + (b.green ? ' (green)' : '') }, { label: 'Outstanding', value: this.money(b.outstanding) }, { label: 'Amount', value: this.money(b.amount) },
        { label: 'Terms', value: `${b.couponRate}% for ${plural(b.tenorYears, 'year')}, interest every ${plural(b.couponMonths, 'month')}, repaid on the last ${plural(b.redemptionInstalments, 'date')}` },
        { label: 'Issued', value: b.issueDate ? this.date(b.issueDate) + (b.isin ? `, ${b.isin}` : '') : 'Not yet' },
        { label: 'Trustee', value: b.trustee }, ...(b.exchange ? [{ label: 'Exchange', value: b.exchange }] : []),
        { label: 'Pledged', value: b.pledged.join(' and ') }, { label: 'Purpose', value: b.purpose },
        ...(e ? [
          { label: 'In escrow', value: this.money(e.balances.escrow) }, { label: 'Interest payment account', value: this.money(e.balances.interest) },
          { label: 'Sinking fund', value: this.money(e.balances.sinking) }, { label: 'Debt service reserve', value: `${this.money(e.balances.reserve)} of ${this.money(b.reserveRequired)}` },
          { label: 'Pledged revenue, a year', value: `${this.money(e.collectedYear)} against ${this.money(e.serviceYear)} due${e.coverage === null ? '' : ` (${e.coverage} times)`}` },
        ] : []),
        { label: 'Incentive', value: b.incentive ? `${this.money(b.incentive.amount)}, claimed ${this.date(b.incentive.claimedOn)} (${b.incentive.reference})` : `${this.money(b.incentiveDue)} at ${b.incentivePercent}%, not claimed` },
      ],
      lists: [
        { title: 'Approvals and issue', empty: 'No approval recorded.', items: [
          ...b.approvals.map((a: any) => ({ title: a.kindName, sub: `${a.reference} · ${this.date(a.date)}` })),
          ...(b.voucher ? [{ title: 'Issue', sub: this.date(b.issueDate), amount: this.money(b.amount), voucher: b.voucher }] : []),
        ] },
        { title: 'Use of the money', empty: b.issueDate ? 'No spending reported yet.' : undefined, items: [
          ...b.uses.map((u: any) => ({ title: u.project, sub: `${u.accountName} · ${this.date(u.spentOn)}`, amount: this.money(u.amount), voucher: u.voucher })),
          ...(b.uses.length ? [{ title: 'Not yet used', amount: this.money(b.unused) }] : []),
        ] },
        { title: 'Escrow passes', empty: b.status === 'OUTSTANDING' ? 'The escrow has not been run.' : undefined, items: b.runs.map((r: any) => ({
          title: `Up to ${this.date(r.on)}`, sub: `Collected ${this.money(r.collected)} · interest ${this.money(r.interest)} · sinking ${this.money(r.sinking)} · reserve ${this.money(r.reserve)} · released ${this.money(r.released)}${r.shortfall ? ' · short ' + this.money(r.shortfall) : ''}`,
          tag: this.stateTag(r.state), voucher: r.voucher,
        })) },
        { title: 'Covenants and disclosures', empty: 'Nothing on the calendar.', items: b.covenants.map((c: any) => ({
          title: c.title, sub: `${c.kind === 'COVENANT' ? 'Covenant' : 'Disclosure'}${c.toWhom ? ' to ' + c.toWhom : ''} · due ${this.date(c.dueOn)}${c.doneOn ? ` · done ${this.date(c.doneOn)} (${c.reference})` : ''}`,
          tag: c.doneOn ? { tone: 'done' as const, text: 'Done' } : c.overdue ? { tone: 'problem' as const, text: 'Overdue' } : { tone: 'pending' as const, text: 'To do' },
          actions: !c.doneOn && b.can.covenant ? [{ label: 'Mark done', open: () => this.done(c) }] : [],
        })) },
        { title: 'Files for the trustee and exchange', items: b.issueDate ? [
          this.file(b, 'schedule', 'Servicing schedule'), this.file(b, 'use', b.green ? 'Green bond use report' : 'Use of the money'),
          this.file(b, 'covenants', 'Covenant and disclosure calendar'), this.file(b, 'escrow', 'Escrow passes'),
        ] : [] },
        { title: 'Servicing schedule', items: b.schedule.map((s: any) => ({
          title: `${s.number}. ${this.date(s.dueOn)}`, sub: `Principal ${this.money(s.principal)} · interest ${this.money(s.interest)}`, amount: this.money(s.principal + s.interest),
          tag: s.interestStatus || s.principalStatus ? this.payTag(s.interestStatus || s.principalStatus) : null,
        })) },
      ],
      note: b.status === 'OUTSTANDING' ? 'Interest and redemption appear in Payments a month before they fall due.' : '',
      actions: [
        ...(b.can.issue ? [{ label: 'Issue', main: true, open: () => this.issue(b) }] : []),
        ...(b.can.approve ? [{ label: 'Record an approval', main: !b.can.issue, open: () => this.approval(b) }] : []),
        ...(b.can.run ? [{ label: 'Run the escrow', main: true, open: () => this.escrow(b) }] : []),
        ...(b.can.use ? [{ label: 'Report spending', open: () => this.use(b) }] : []),
        ...(b.can.covenant ? [{ label: 'Add to the calendar', open: () => this.covenant(b) }] : []),
        ...(b.can.claim ? [{ label: 'Claim the incentive', open: () => this.claim(b) }] : []),
        ...(b.can.receive ? [{ label: 'Record incentive received', open: () => this.receive(b) }] : []),
        ...(b.can.drop ? [{ label: 'Drop the proposal', ask: 'Why it is dropped', run: (reason: string) => this.post(`/bonds/${b.id}/drop`, { reason }) }] : []),
      ],
    };
  };

  private file(b: any, kind: string, title: string) {
    return { title, actions: [{ label: 'Download', download: { path: `/bonds/${b.id}/export`, query: { kind }, name: `${b.bondNo}-${kind}.csv` } }] };
  }

  private approval(b: any): void {
    this.openForm({
      heading: 'Record an approval', submit: 'Record', note: b.name,
      fields: [
        { key: 'kind', label: 'From', type: 'select', options: [{ value: 'COUNCIL', label: 'Council resolution' }, { value: 'STATE', label: 'State government' }, { value: 'OTHER', label: 'Other' }] },
        { key: 'reference', label: 'Resolution or order' }, { key: 'approvedOn', label: 'Dated', type: 'date', max: this.today },
      ],
      send: (v) => this.post(`/bonds/${b.id}/approvals`, v), done: () => 'The approval is recorded.',
    });
  }

  private issue(b: any): void {
    this.openForm({
      heading: `Issue ${b.bondNo}`, submit: 'Record the issue', note: `${this.money(b.amount)}. The receipt voucher goes for approval and the schedule is drawn up.`,
      fields: [{ key: 'issueDate', label: 'Issued on', type: 'date', max: this.today }, { key: 'isin', label: 'ISIN', optional: true }, { key: 'alreadyInBooks', label: 'Already in the opening balances (no voucher)', type: 'checkbox' }],
      values: { issueDate: this.today },
      send: (v) => this.post(`/bonds/${b.id}/issue`, v), done: () => 'The issue is recorded.',
    });
  }

  /** Shows what today's pass would move before it is made. */
  private escrow(b: any): void {
    const say = (then: () => void) => { this.recordOpen.set(false); then(); };  // the answer shows on the page, not behind the record
    this.fin.get<any>(`/bonds/${b.id}/escrow`, { on: this.today }).subscribe({
      next: (p) => !p.routed && !p.released && Object.values(p.given).every((v) => !v)
        ? say(() => this.outcome.set({ tone: 'warn', text: `Nothing to move: no pledged collections since ${this.date(p.from)} and nothing waiting in escrow.${p.shortfall ? ' The accounts are short of their targets by ' + this.money(p.shortfall) + '.' : ''}` }))
        : this.openForm({
        heading: 'Run the escrow', submit: 'Make the pass',
        note: `Pledged collections since ${this.date(p.from)}: ${this.money(p.collected)}, of which ${this.money(p.routed)} moves into escrow. ` +
          `Interest payment account ${this.money(p.given.interest)}, sinking fund ${this.money(p.given.sinking)}, reserve ${this.money(p.given.reserve)}, released ${this.money(p.released)}` +
          (p.shortfall ? `. Short of the targets by ${this.money(p.shortfall)}.` : '.'),
        fields: [], send: () => this.post(`/bonds/${b.id}/escrow`, { on: this.today }), done: (r: any) => `Voucher ${r.number} was sent for approval.`,
      }),
      error: (e) => say(() => this.failed(e)),
    });
  }

  private use(b: any): void {
    this.openPick({
      heading: 'Report spending from the bond', submit: 'Report', path: `/bonds/${b.id}/spending`, ask: 'Project',
      note: `${this.money(b.unused)} of the issue is not yet used. Only posted spending of the bond’s fund since the issue is listed.`,
      placeholder: 'Voucher, words or account', empty: 'No spending is free to report', title: (x) => x.narration,
      sub: (x) => `${this.date(x.date)} · ${x.voucherNo} · ${x.accountName}`, amount: (x) => x.amount,
      send: (ids, project) => this.post(`/bonds/${b.id}/uses`, { voucherLineIds: ids, project }), done: 'The spending is reported against the bond.',
    });
  }

  private covenant(b: any): void {
    this.openForm({
      heading: 'Add to the calendar', submit: 'Add',
      fields: [
        { key: 'kind', label: 'Kind', type: 'select', options: [{ value: 'DISCLOSURE', label: 'Disclosure to make' }, { value: 'COVENANT', label: 'Covenant to keep' }] },
        { key: 'title', label: 'What' }, { key: 'toWhom', label: 'To', optional: true }, { key: 'dueOn', label: 'Due', type: 'date' },
        { key: 'repeatMonths', label: 'Repeats every (months)', type: 'number', hint: '0 if once' },
      ],
      values: { kind: 'DISCLOSURE', repeatMonths: 0 },
      send: (v) => this.post(`/bonds/${b.id}/covenants`, v), done: () => 'Added.',
    });
  }

  private done(c: any): void {
    this.openForm({
      heading: 'Mark done', submit: 'Save', note: c.title,
      fields: [{ key: 'doneOn', label: 'Done on', type: 'date', max: this.today }, { key: 'reference', label: 'Filing or letter reference' }],
      values: { doneOn: this.today },
      send: (v) => this.post(`/covenants/${c.id}/done`, v), done: () => (c.repeatMonths ? 'Done. The next date is on the calendar.' : 'Done.'),
    });
  }

  private claim(b: any): void {
    this.openForm({
      heading: 'Claim the incentive', submit: 'Record the claim', note: `${this.money(b.incentiveDue)}, ${b.incentivePercent}% of the issue. Confirm the rate against the current scheme.`,
      fields: [{ key: 'claimedOn', label: 'Claimed on', type: 'date', max: this.today }, { key: 'reference', label: 'Claim reference' }],
      values: { claimedOn: this.today },
      send: (v) => this.post(`/bonds/${b.id}/incentive`, v), done: () => 'The claim is recorded.',
    });
  }

  private receive(b: any): void {
    const fields = () => [
      { key: 'receivedOn', label: 'Received on', type: 'date' as const, max: this.today }, { key: 'bankAccountId', label: 'Received into', type: 'select' as const, options: this.banks() },
      { key: 'incomeHeadId', label: 'Income account', type: 'head' as const, query: { headType: 'INCOME' } },
    ];
    const today = this.today;
    this.openForm({
      heading: 'Incentive received', submit: 'Send for approval', note: this.money(b.incentive.amount), get fields() { return fields(); },
      values: { receivedOn: today }, send: (v) => this.post(`/bonds/${b.id}/incentive/receipt`, v), done: () => 'The receipt was sent for approval.',
    });
  }
}
