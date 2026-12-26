import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { dateText, moneyExact, moneyShort, plural } from '../../../shared/format/pj-format';
import { RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { askAgainAsk, nocAnswerAsk, objectionAsk } from '../bpm-steps';
import { BpmCompletionRow, BpmNocRow, BpmObjection, sqm } from '../bpm-utils';

interface Cess { remitNo: string; upto: string; amount: number; permits: number; createdBy: string; createdAt: string; state: string; paidOn: string | null; utr: string | null }
interface CessPage { waiting: { amount: number; permits: number; oldest: string | null; sendBy: string | null }; payee: string; source: string }

const PHASE: Record<string, string> = { PERMIT: 'Before the permit' };

/** The lists that cut across applications: questions to departments, finished buildings, objections and the labour cess. */
@Component({
  selector: 'app-bpm-lists',
  standalone: true,
  imports: [...PJ_UI, WorkRegisterComponent],
  template: `
    @switch (page()) {
      @case ('nocs') { <pj-work-register [spec]="nocs" [api]="bpm" /> }
      @case ('finished') { <pj-work-register [spec]="finished" [api]="bpm" /> }
      @case ('objections') { <pj-work-register [spec]="objections" [api]="bpm" /> }
      @case ('cess') {
        @if (cessNow(); as c) {
          <div class="pj-figures">
            <pj-figure label="Waiting to be sent" [value]="short(c.waiting.amount)" [exact]="money(c.waiting.amount)" [context]="c.waiting.permits ? plural(c.waiting.permits, 'permit') : 'Everything has been sent'" />
            <pj-figure label="Send it by" [value]="c.waiting.sendBy ? date(c.waiting.sendBy) : 'Nothing due'" [context]="c.waiting.oldest ? (late(c.waiting.sendBy) ? 'This day has passed. ' : '') + 'The oldest was collected on ' + date(c.waiting.oldest) : ''" />
            <pj-figure label="Goes to" value="Welfare board" [context]="c.payee" />
          </div>
        }
        <pj-work-register [spec]="cess" [api]="bpm" (saved)="waiting()" />
      }
    }
  `,
  styles: `:host { display: flex; flex-direction: column; gap: var(--pj-space-4); min-width: 0; }`,
})
export class BpmListsComponent implements OnInit {
  readonly page = input.required<string>();
  readonly navigate = output<string>();
  readonly bpm = inject(BpmService);
  readonly cessNow = signal<CessPage | null>(null);
  readonly money = moneyExact;
  readonly short = moneyShort;
  readonly date = dateText;
  readonly plural = plural;
  private see = (r: { appNo: string }) => ({ text: 'Open the application', run: () => this.navigate.emit('application/' + r.appNo) });

  readonly nocs: RegisterSpec<BpmNocRow> = {
    path: '/nocs', label: 'NOCs from departments', one: 'NOC', many: 'NOCs', placeholder: 'Application, project or department', icon: 'ri-file-copy-2-line', emptyHeading: 'No NOC here', emptyText: 'Departments are asked by themselves once the fee is paid.',
    id: (r) => r.id, title: (r) => r.name, stateHead: 'Answer',
    tag: (r) => (r.state === 'ASKED' ? (r.late ? { text: 'Late', tone: 'problem' } : { text: 'Asked', tone: 'pending' }) : r.state === 'REFUSED' ? { text: 'Refused', tone: 'problem' } : { text: r.state === 'DEEMED' ? 'Taken as given' : 'Given', tone: 'done' }),
    groups: [{ value: 'ASKED', text: 'Waiting', count: (p) => p.counts?.ASKED }, { value: 'LATE', text: 'Late', count: (p) => p.counts?.LATE }, { value: 'REFUSED', text: 'Refused' }, { value: '', text: 'All' }],
    columns: [
      { head: 'NOC', text: (r) => r.name, note: (r) => r.authority, noteHead: 'Department' }, { head: 'Building', text: (r) => r.projectName, note: (r) => r.appNo, noteHead: 'Application' },
      { head: 'Asked', text: (r) => dateText(r.askedAt), note: (r) => (r.reminders ? `reminded ${r.reminders === 1 ? 'once' : r.reminders + ' times'}` : ''), from: 'md' }, { head: 'Due', text: (r) => dateText(r.dueAt) },
    ],
    facts: (r) => [...fact('Department', r.authority), ...fact('Building', r.projectName), ...fact('Application', r.appNo), ...fact('Asked for', PHASE[r.phase] || 'The occupancy certificate'), ...fact('Asked on', dateText(r.askedAt)), ...fact('Due', dateText(r.dueAt)),
      ...fact('Reminders sent', r.reminders || ''), ...fact('Fire NOC application', r.linkNo), ...fact('Answered on', r.answeredAt ? dateText(r.answeredAt) : ''), ...fact('Reference', r.ref), ...fact('Remark', r.remark)],
    actions: (r) => [...(r.state === 'ASKED' && !r.linkNo ? [{ text: 'Record the answer', ask: () => nocAnswerAsk(r, r.name) }] : []), ...(r.state === 'REFUSED' ? [{ text: 'Ask again', ask: () => askAgainAsk(r, r.name) }] : []), this.see(r)], exports: true,
  };

  readonly finished: RegisterSpec<BpmCompletionRow> = {
    path: '/completions', label: 'Finished buildings', one: 'notice', many: 'notices', placeholder: 'Project, application or certificate number', icon: 'ri-home-smile-line', emptyHeading: 'No finished building here', emptyText: 'Owners tell the city here when a building, or a part of it, is finished.',
    id: (r) => r.id, title: (r) => (r.partName ? `${r.projectName}, ${r.partName}` : r.projectName),
    tag: (r) => (r.state === 'ISSUED' ? { text: 'Certificate given', tone: 'done' } : r.state === 'FIX' ? { text: 'Owner to put right', tone: 'problem' } : r.state === 'NOTICE' ? { text: 'To inspect', tone: 'pending' } : r.waits.length ? { text: 'Inspected, waiting', tone: 'pending' } : { text: 'Ready to issue', tone: 'info' }),
    groups: [{ value: '', text: 'To do', count: (p) => p.counts?.OPEN }, { value: 'ISSUED', text: 'Certificates given', count: (p) => p.counts?.ISSUED }],
    columns: [
      { head: 'Building', text: (r) => r.projectName, note: (r) => r.appNo, noteHead: 'Application' }, { head: 'What is finished', text: (r) => r.partName || 'The whole building', note: (r) => plural(r.units.length, 'unit'), noteHead: 'Units' }, { head: 'Area', text: (r) => sqm(r.declaredSqm), num: true, from: 'md' },
      { head: 'Due', text: (r) => (r.certificateNo ? dateText(r.issuedAt) : dateText(r.dueAt)), note: (r) => r.certificateNo || '' },
    ],
    facts: (r) => [...fact('Owner', r.applicantName), ...fact('Address', r.address), ...fact('Finished', r.partName || 'The whole building'), ...fact('Area', sqm(r.declaredSqm)), ...fact('Units', r.units.map((u) => u.name).join(', ')), ...fact('Notice given', dateText(r.noticeAt)),
      ...fact('Certificate due by', dateText(r.dueAt)), ...fact('Inspected on', r.inspectedAt ? dateText(r.inspectedAt) : ''), ...fact('Still to come', r.waits.join('. ')), ...fact('Certificate', r.certificateNo)],
    actions: (r) => [this.see(r)], exports: true,
  };

  readonly late = (d: string | null) => !!d && new Date(d).getTime() < Date.now();

  readonly objections: RegisterSpec<BpmObjection> = {
    path: '/objections', label: 'Objections', one: 'objection', many: 'objections', placeholder: 'Objection, permit or project', icon: 'ri-discuss-line', emptyHeading: 'No objections here', emptyText: 'Permits given on the owner’s word are published, and anyone can object for 21 days.',
    id: (o) => o.objectionNo, title: (o) => o.objectionNo, tag: (o) => (o.state === 'OPEN' ? { text: 'To answer', tone: 'pending' } : o.state === 'UPHELD' ? { text: 'Permit cancelled', tone: 'problem' } : { text: 'Permit stands', tone: 'done' }),
    groups: [{ value: 'OPEN', text: 'To answer', count: (p) => p.counts?.OPEN }, { value: '', text: 'All' }],
    columns: [{ head: 'Objection', text: (o) => o.text, note: (o) => o.objectionNo, noteHead: 'Number' }, { head: 'Building', text: (o) => o.projectName, note: (o) => o.permitNo, noteHead: 'Permit' }, { head: 'From', text: (o) => o.name, from: 'md' }, { head: 'Received', text: (o) => dateText(o.filedAt) }],
    facts: (o) => [...fact('What they say', o.text), ...fact('From', o.name), ...fact('Mobile', o.mobile), ...fact('Received', dateText(o.filedAt)), ...fact('Building', o.projectName), ...fact('Permit', o.permitNo), ...fact('Finding', o.answer), ...fact('Answered by', o.answeredBy ? `${o.answeredBy}, ${dateText(o.answeredAt)}` : '')],
    actions: (o) => [...(o.state === 'OPEN' ? [{ text: 'Give the answer', ask: objectionAsk }] : []), this.see(o)], exports: true,
  };

  readonly cess: RegisterSpec<Cess> = {
    path: '/cess', label: 'Labour cess sent', one: 'remittance', many: 'remittances', placeholder: 'Remittance number', icon: 'ri-group-line', emptyHeading: 'Nothing sent yet', emptyText: 'Send what was collected, and Finance pays it to the welfare board.', id: (c) => c.remitNo, title: (c) => c.remitNo,
    tag: (c) => (c.state === 'PAID' ? { text: 'Paid', tone: 'done' } : c.state === 'ORDERED' ? { text: 'Payment ordered', tone: 'info' } : { text: 'With Finance', tone: 'pending' }),
    columns: [{ head: 'Remittance', text: (c) => c.remitNo, note: (c) => dateText(c.createdAt), noteHead: 'Sent on' }, { head: 'Collected up to', text: (c) => dateText(c.upto) }, { head: 'Permits', text: (c) => String(c.permits), num: true, from: 'md' }, { head: 'Amount', text: (c) => moneyExact(c.amount), num: true }],
    facts: (c) => [...fact('Collected up to', dateText(c.upto)), ...fact('Permits', c.permits), ...fact('Amount', moneyExact(c.amount)), ...fact('Sent by', `${c.createdBy}, ${dateText(c.createdAt)}`), ...fact('Paid on', c.paidOn ? dateText(c.paidOn) : ''), ...fact('Bank reference', c.utr)],
    add: [{ text: 'Send the cess', ask: () => {
      const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
      return { heading: 'Send the labour cess', path: '/cess', saveText: 'Send it to Finance', intro: `${moneyExact(this.cessNow()?.waiting.amount ?? 0)} is waiting in all. Finance checks it and pays the welfare board.`,
        fields: [{ key: 'upto', label: 'Collected up to and including', kind: 'date', value: today, max: today }], done: (x: any) => x.message };
    } }], exports: true,
  };

  ngOnInit(): void {
    if (this.page() === 'cess') this.waiting();
  }

  waiting(): void {
    this.bpm.get<CessPage>('/cess', { limit: 1 }).subscribe({ next: (c) => this.cessNow.set(c), error: () => undefined });
  }
}
