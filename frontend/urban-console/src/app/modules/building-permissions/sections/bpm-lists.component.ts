import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { dateText, moneyExact, moneyShort, plural } from '../../../shared/format/pj-format';
import { Ask, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { askAgainAsk, nocAnswerAsk, objectionAsk } from '../bpm-steps';
import { BpmChangeRow, BpmPro, BpmTreeRow, CHANGE_KIND, changeLines, changeState, treeState } from '../bpm-site';
import { decideChangeAsk, decideTreesAsk } from '../bpm-site-steps';
import { BpmCompletionRow, BpmNocRow, BpmObjection, sqm, today } from '../bpm-utils';

interface Cess { remitNo: string; upto: string; amount: number; permits: number; createdBy: string; createdAt: string; state: string; paidOn: string | null; utr: string | null }
interface CessPage { waiting: { amount: number; permits: number; oldest: string | null; sendBy: string | null }; payee: string; source: string }

const PROFESSIONS = [{ value: 'ARCHITECT', text: 'Architect' }, { value: 'ENGINEER', text: 'Engineer' }, { value: 'STRUCTURAL', text: 'Structural engineer' }, { value: 'SURVEYOR', text: 'Surveyor' }, { value: 'PLANNER', text: 'Town planner' }, { value: 'INSPECTOR', text: 'Inspection agency' }];
const count = (n: number, one: string) => `${n} ${n === 1 ? one : one + 's'}`;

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
      @case ('changes') { <pj-work-register [spec]="changes" [api]="bpm" /> }
      @case ('trees') { <pj-work-register [spec]="trees" [api]="bpm" /> }
      @case ('people') { <pj-work-register [spec]="people" [api]="bpm" /> }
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

  readonly changes: RegisterSpec<BpmChangeRow> = {
    path: '/changes', label: 'Changes to permits', one: 'change', many: 'changes', placeholder: 'Change, permit, project or owner', icon: 'ri-file-edit-line', emptyHeading: 'No change here', emptyText: 'Owners ask here for a revised plan, more time, or the permit in a new owner’s name.',
    id: (c) => c.changeNo, title: (c) => `${CHANGE_KIND[c.kind]}: ${c.projectName}`, tag: (c) => (c.late ? { text: 'Late', tone: 'problem' } : { text: changeState(c.state)[0], tone: changeState(c.state)[1] }),
    groups: [{ value: 'OFFICE', text: 'To decide', count: (p) => p.counts?.OFFICE }, { value: 'FEE_DUE', text: 'Fee to pay', count: (p) => p.counts?.FEE_DUE }, { value: 'DONE', text: 'Approved', count: (p) => p.counts?.DONE }, { value: 'REFUSED', text: 'Refused', count: (p) => p.counts?.REFUSED }, { value: '', text: 'All' }],
    filters: [{ key: 'kind', label: 'What changes', options: Object.entries(CHANGE_KIND).map(([value, text]) => ({ value, text })) }],
    columns: [{ head: 'What changes', text: (c) => CHANGE_KIND[c.kind], note: (c) => c.changeNo, noteHead: 'Number' }, { head: 'Building', text: (c) => c.projectName, note: (c) => c.permitNo, noteHead: 'Permit' }, { head: 'From', text: (c) => c.applicantName, from: 'md' }, { head: 'Fee', text: (c) => moneyExact(c.fee), num: true, from: 'md' },
      { head: 'Decide by', text: (c) => (c.decidedAt ? dateText(c.decidedAt) : c.dueAt ? dateText(c.dueAt) : 'After the fee is paid') }],
    facts: (c) => [...fact('Building', c.projectName), ...fact('Permit', c.permitNo), ...fact('Owner', c.applicantName), ...changeLines(c, dateText as (d: string | null) => string).flatMap((l) => fact(l.label, `${l.was}, becomes ${l.now}`)), ...fact('Why', c.wants.reason), ...fact('Rules the new plan breaks', c.checks.filter((k) => !k.ok).map((k) => k.en).join(', ')),
      ...fact('Departments asked again', c.nocs.map((n) => `${n.en}${n.state === 'ASKED' ? ' (waiting)' : ''}`).join(', ')), ...fact('Fee', `${moneyExact(c.fee)}${c.paidAt ? `, paid ${dateText(c.paidAt)}` : ''}`), ...fact('Decided', c.decidedAt ? `${c.decidedBy}, ${dateText(c.decidedAt)}` : ''), ...fact('Remark', c.remark)],
    actions: (c) => [...(c.state === 'OFFICE' ? [{ text: 'Decide', ask: () => decideChangeAsk(c, c) }] : []), this.see(c)], exports: true,
  };

  readonly trees: RegisterSpec<BpmTreeRow> = {
    path: '/trees', label: 'Trees on building plots', one: 'list of trees', many: 'lists of trees', placeholder: 'Number, project or address', icon: 'ri-plant-line', emptyHeading: 'No trees here', emptyText: 'Owners list the trees on a plot before work starts.',
    id: (t) => t.caseNo, title: (t) => t.projectName, tag: (t) => ({ text: treeState(t.state)[0], tone: treeState(t.state)[1] }),
    groups: [{ value: 'ASKED', text: 'To decide', count: (p) => p.counts?.ASKED }, { value: 'DEPOSIT', text: 'Deposit to pay', count: (p) => p.counts?.DEPOSIT }, { value: 'GIVEN', text: 'Trees to plant', count: (p) => p.counts?.GIVEN }, { value: 'PLANTED', text: 'To look at', count: (p) => p.counts?.PLANTED }, { value: 'CLOSED', text: 'Closed', count: (p) => p.counts?.CLOSED }, { value: '', text: 'All' }],
    columns: [{ head: 'Building', text: (t) => t.projectName, note: (t) => t.caseNo, noteHead: 'Number' }, { head: 'Trees', text: (t) => count(t.trees.length, 'tree'), note: (t) => `${t.trees.filter((k) => k.what === 'FELL').length} to fell, ${t.trees.filter((k) => k.what === 'SHIFT').length} to move`, noteHead: 'That go' },
      { head: 'New trees', text: (t) => String(t.toPlant), num: true, from: 'md' }, { head: 'Deposit', text: (t) => moneyExact(t.deposit), num: true, from: 'md' }, { head: 'Asked', text: (t) => dateText(t.askedAt) }],
    facts: (t) => [...fact('Owner', t.applicantName), ...fact('Address', t.address), ...fact('To fell', t.trees.filter((k) => k.what === 'FELL').map((k) => `${k.species}, ${k.girthCm} cm`).join('; ')), ...fact('To move', t.trees.filter((k) => k.what === 'SHIFT').map((k) => `${k.species}, ${k.girthCm} cm`).join('; ')),
      ...fact('Stay', t.trees.filter((k) => k.what === 'KEEP').map((k) => `${k.species}, ${k.girthCm} cm`).join('; ')), ...fact('Why', t.reason), ...fact('New trees to plant', t.toPlant || ''), ...fact('Planted', t.planted.map((p) => `${p.count} ${p.species}, ${p.where}`).join('; ')), ...fact('Deposit', `${moneyExact(t.deposit)}${t.paidAt ? `, paid ${dateText(t.paidAt)}` : ''}`),
      ...fact('Leave', t.leaveNo ? `${t.leaveNo}, until ${dateText(t.leaveUntil!)}` : ''), ...fact('Decided', t.decidedAt ? `${t.decidedBy}, ${dateText(t.decidedAt)}` : ''), ...fact('Remark', t.remark), ...fact('Trees that grow', t.alive)],
    actions: (t) => [...(t.state === 'ASKED' ? [{ text: 'Decide', ask: () => decideTreesAsk(t, t) }] : []), this.see(t)], exports: true,
  };

  private changePro(p: BpmPro, over: Partial<Ask>): Ask {
    return { heading: p.name, path: `/professionals/change?licence=${encodeURIComponent(p.licenceNo)}`, saveText: 'Save', fields: [], ...over };
  }

  readonly people: RegisterSpec<BpmPro> = {
    path: '/professionals', label: 'Licensed professionals', one: 'professional', many: 'professionals', placeholder: 'Name, firm or licence number', icon: 'ri-pencil-ruler-2-line', emptyHeading: 'No professional here', emptyText: 'Add the architects, engineers and agencies whose certificates the city accepts.',
    id: (p) => p.licenceNo, title: (p) => p.name, tag: (p) => (p.state === 'ACTIVE' ? { text: 'Active', tone: 'done' } : p.state === 'SUSPENDED' ? { text: 'Suspended', tone: 'problem' } : { text: 'Ran out', tone: 'pending' }),
    groups: [{ value: '', text: 'All' }, { value: 'ACTIVE', text: 'Active', count: (p) => p.counts?.ACTIVE }, { value: 'RAN_OUT', text: 'Ran out', count: (p) => p.counts?.RAN_OUT }, { value: 'SUSPENDED', text: 'Suspended', count: (p) => p.counts?.SUSPENDED }],
    filters: [{ key: 'kind', label: 'Profession', options: PROFESSIONS }],
    columns: [{ head: 'Name', text: (p) => p.name, note: (p) => (p.firm && p.firm !== p.name ? p.firm : ''), noteHead: 'Firm' }, { head: 'Profession', text: (p) => p.kindEn }, { head: 'Licence', text: (p) => p.licenceNo, from: 'md' }, { head: 'Good until', text: (p) => dateText(p.validTo) }],
    facts: (p) => [...fact('Profession', p.kindEn), ...fact('Licence', p.licenceNo), ...fact('Firm', p.firm), ...fact('Mobile', p.mobile), ...fact('Good until', dateText(p.validTo)), ...fact('Why suspended', p.state === 'SUSPENDED' ? p.note : ''), ...fact('Last changed by', p.changedBy)],
    actions: (p) => [
      { text: 'Renew', ask: () => this.changePro(p, { saveText: 'Save', intro: 'The new last day of the licence, and the number to reach them on.', fields: [{ key: 'validTo', label: 'Good until', kind: 'date', value: p.validTo, min: today() }, { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true, value: p.mobile || '' }], done: () => `${p.name} is up to date.` }) },
      p.state === 'SUSPENDED' ? { text: 'End the suspension', ask: () => this.changePro(p, { saveText: 'End the suspension', intro: 'Their certificates are accepted again.', body: () => ({ suspended: false }), done: () => `${p.name} can certify again.` }) }
        : { text: 'Suspend', danger: true, ask: () => this.changePro(p, { saveText: 'Suspend', danger: true, intro: 'No new certificate of theirs is accepted. What they certified before stands.', fields: [{ key: 'note', label: 'Why', kind: 'long', min: 5 }], body: (v) => ({ suspended: true, note: v['note'] }), done: () => `${p.name} is suspended.` }) },
    ],
    add: [{ text: 'Add a professional', ask: () => ({ heading: 'Add a professional', path: '/professionals', saveText: 'Add', fields: [{ key: 'kind', label: 'Profession', kind: 'select', options: PROFESSIONS }, { key: 'licenceNo', label: 'Licence number', kind: 'text', min: 3, max: 60 }, { key: 'name', label: 'Name', kind: 'text', min: 2, max: 150 },
      { key: 'firm', label: 'Firm', kind: 'text', optional: true, max: 150 }, { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true }, { key: 'validTo', label: 'Good until', kind: 'date', min: today() }], done: (x: any) => `${x.name} is on the register.` }) }], exports: true,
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
