import { Component, OnInit } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';

/** Grants (FIN-F06): sanctions and releases, spending charged to each grant, and utilisation certificates. */
@Component({
  selector: 'app-fin-grants',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (can('grants.manage')) {
      <div class="fin-switches"><span></span><button type="button" class="pj-btn pj-btn-main" (click)="newGrant()"><app-icon name="ri-add-line" [size]="18"></app-icon> Record a grant</button></div>
    }
    <app-fin-table [register]="list" [columns]="columns" label="Grants" placeholder="Number, name or sanction" one="grant" many="grants" icon="ri-medal-line"
      emptyHeading="No grants recorded" emptyText="Record a sanction to follow its releases and spending." (chosen)="openRecord('/grants/' + $event.id)" />
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinGrantsComponent extends FinRegisterScreen implements OnInit {
  readonly list = this.register('/grants');
  readonly columns: FinColumn[] = [
    { head: 'Grant', text: (g) => g.name, sub: (g) => `${g.grantNo} · ${g.sourceName} · ${g.nature === 'CAPITAL' ? 'capital' : 'revenue'}` },
    { head: 'Sanctioned', num: true, hide: 'md', text: (g) => this.money(g.amount) },
    { head: 'Released', num: true, hide: 'lg', text: (g) => this.money(g.released) },
    { head: 'Used', num: true, hide: 'lg', text: (g) => this.money(g.used) },
    { head: 'Unspent', num: true, text: (g) => this.money(g.unspent) },
    { head: 'Status', tag: (g) => (g.status === 'CLOSED' ? { tone: 'neutral', text: 'Closed' } : g.lapsed ? { tone: 'problem', text: 'Past its last date' } : { tone: 'done', text: 'Active' }) },
  ];

  ngOnInit(): void {
    this.loadChoices();
    this.list.load();
  }

  refresh(): void {
    this.list.load();
  }

  newGrant(): void {
    this.openForm({
      heading: 'Record a grant', submit: 'Record the grant',
      get fields() { return fields(); },
      send: (v) => this.post('/grants', { ...v, usedHeadId: v['nature'] === 'REVENUE' ? v['incomeHeadId'] : v['capitalHeadId'] }),
      done: (g: any) => `Grant ${g.grantNo} is recorded.`,
    });
    const fields = () => [
      { key: 'name', label: 'Name of the grant' },
      { key: 'source', label: 'From', type: 'select' as const, options: [{ value: 'CENTRAL', label: 'Central government' }, { value: 'STATE', label: 'State government' }, { value: 'OTHER', label: 'Other' }] },
      { key: 'nature', label: 'Kind', type: 'select' as const, options: [{ value: 'REVENUE', label: 'For running costs (becomes income)' }, { value: 'CAPITAL', label: 'For assets (becomes capital contribution)' }] },
      { key: 'sanctionRef', label: 'Sanction order' }, { key: 'sanctionDate', label: 'Sanction date', type: 'date' as const, max: this.today },
      { key: 'amount', label: 'Sanctioned amount (₹)', type: 'number' as const },
      { key: 'bankAccountId', label: 'Scheme bank account', type: 'select' as const, options: this.banks() },
      { key: 'unspentHeadId', label: 'Unspent money is held in', type: 'head' as const, query: { headType: 'LIABILITY' } },
      { key: 'incomeHeadId', label: 'Used money is income in', type: 'head' as const, query: { headType: 'INCOME' }, show: (v: any) => v.nature === 'REVENUE' },
      { key: 'capitalHeadId', label: 'Used money is capital contribution in', type: 'head' as const, query: { headType: 'LIABILITY' }, show: (v: any) => v.nature === 'CAPITAL' },
      { key: 'conditions', label: 'Conditions', type: 'textarea' as const, optional: true },
      { key: 'validUntil', label: 'To be used by', type: 'date' as const, optional: true },
    ];
  }

  readonly describe = (g: any): FinRecord => ({
    heading: g.grantNo,
    tag: g.status === 'CLOSED' ? { tone: 'neutral', text: 'Closed' } : { tone: 'done', text: 'Active' },
    warnings: g.lapsed ? ['The date it had to be used by has passed.'] : [],
    rows: [
      { label: 'Grant', value: g.name }, { label: 'Unspent', value: this.money(g.unspent) }, { label: 'Sanctioned', value: this.money(g.amount) },
      { label: 'Released', value: this.money(g.released) }, { label: 'Used', value: this.money(g.used) },
      { label: 'Sanction', value: `${g.sanctionRef}, ${this.date(g.sanctionDate)}` }, { label: 'Fund', value: g.fundName },
      { label: 'Bank account', value: g.bankLabel }, { label: 'Unspent held in', value: g.unspentAccount }, { label: 'Used goes to', value: g.usedAccount },
      ...(g.validUntil ? [{ label: 'To be used by', value: this.date(g.validUntil) }] : []),
      ...(g.conditions ? [{ label: 'Conditions', value: g.conditions }] : []),
    ],
    lists: [
      { title: 'Releases', empty: 'Nothing released yet.', items: g.releases.map((r: any) => ({ title: r.reference, sub: this.date(r.date), amount: this.money(r.amount), tag: this.stateTag(r.state), voucher: r.voucher })) },
      { title: 'Spending charged', empty: 'No spending charged yet.', items: g.uses.map((u: any) => ({ title: u.project, sub: `${u.accountName} · spent ${this.date(u.spentOn)} (${u.spentVoucher})`, amount: this.money(u.amount), tag: this.stateTag(u.state), voucher: u.voucher })) },
      { title: 'Utilisation certificates', items: g.certificates.map((c: any) => ({
        title: c.number, sub: `${this.date(c.from)} to ${this.date(c.to)} · used ${this.money(c.figures.utilised)} · prepared by ${this.who(c.preparedBy)}`,
        tag: c.status === 'APPROVED' ? { tone: 'done' as const, text: 'Approved' } : c.status === 'PREPARED' ? { tone: 'pending' as const, text: 'Waiting for approval' } : { tone: 'problem' as const, text: 'Sent back' },
        actions: [
          ...(c.canApprove ? [{ label: 'Approve', run: () => this.post(`/grant-certificates/${c.id}/approve`) }] : []),
          ...(c.canReject ? [{ label: 'Send back', ask: 'Why it goes back', run: (reason: string) => this.post(`/grant-certificates/${c.id}/reject`, { reason }) }] : []),
          { label: 'Download', download: { path: `/grant-certificates/${c.id}/export`, name: `${c.number}.csv` } },
        ],
      })) },
    ],
    actions: [
      ...(g.can.use ? [{ label: 'Charge spending', main: true, open: () => this.chargeSpending(g) }] : []),
      ...(g.can.release ? [{ label: 'Record a release', open: () => this.release(g) }] : []),
      ...(g.can.certify ? [{ label: 'Prepare certificate', open: () => this.certificate(g) }] : []),
      ...(g.can.close ? [{ label: 'Close the grant', ask: 'Why it is closed', run: (reason: string) => this.post(`/grants/${g.id}/close`, { reason }) }] : []),
    ],
  });

  private release(g: any): void {
    this.openForm({
      heading: 'Record a release', submit: 'Record', note: g.name,
      fields: [
        { key: 'releaseDate', label: 'Received on', type: 'date', max: this.today }, { key: 'amount', label: 'Amount (₹)', type: 'number' },
        { key: 'reference', label: 'Release order or bank reference' }, { key: 'alreadyInBooks', label: 'Already in the opening balances (no voucher)', type: 'checkbox' },
      ],
      values: { releaseDate: this.today },
      send: (v) => this.post(`/grants/${g.id}/releases`, v),
      done: () => 'The release is recorded. Its receipt voucher goes for approval.',
    });
  }

  private chargeSpending(g: any): void {
    this.openPick({
      heading: 'Charge spending to the grant', submit: 'Charge', path: `/grants/${g.id}/spending`, ask: 'Project',
      note: `${this.money(g.unspent)} of released money is unspent. Only posted spending of the grant’s fund is listed.`,
      placeholder: 'Voucher, words or account', empty: 'No spending is free to charge', title: (x) => x.narration,
      sub: (x) => `${this.date(x.date)} · ${x.voucherNo} · ${x.accountName}`, amount: (x) => x.amount,
      send: (ids, project) => this.post(`/grants/${g.id}/uses`, { voucherLineIds: ids, project }), done: 'The charge was sent for approval.',
    });
  }

  private certificate(g: any): void {
    this.openForm({
      heading: 'Prepare a utilisation certificate', submit: 'Send for approval', note: g.name,
      fields: [{ key: 'from', label: 'From', type: 'date', max: this.today }, { key: 'to', label: 'To', type: 'date', max: this.today }],
      values: { from: g.sanctionDate, to: this.today },
      send: (v) => this.post(`/grants/${g.id}/certificates`, v),
      done: () => 'The certificate was sent for approval.',
    });
  }
}
