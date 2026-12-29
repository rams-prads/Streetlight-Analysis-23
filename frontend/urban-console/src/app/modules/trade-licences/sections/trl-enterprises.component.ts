import { Component, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TrlAccess, TrlEnterpriseRow, TrlWindowRow } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { downloadCsv } from '../../property-tax/ptx-utils';
import { numberAsk } from '../trl-steps';
import { WINDOW_GUIDE, windowNeeds, windowRows } from '../trl-file';
import { appStatusOf, errorText } from '../trl-utils';

interface Word { code: string; name: string }
interface Loaded { opened: { windowRef: string; applicationNo: string; decideBy: string }[]; known: number; problems: { row: number; windowRef: string; why: string }[]; message: string }

/**
 * Enterprises and the single window (TRL-FR-023): small enterprises, startups and home businesses whose registration number has
 * to be looked up, since the national registers are not connected; and the applications the state's portal sends, each with its
 * own last day, with the file that tells the state how they stand.
 */
@Component({
  selector: 'app-trl-enterprises',
  standalone: true,
  imports: [IconComponent, WorkRegisterComponent],
  template: `
    <div class="trl-tabs" role="tablist" aria-label="Enterprises" (keydown)="tabKey($event)">
      @for (t of tabs; track t.key) {
        <button type="button" role="tab" [id]="'trl-etab-' + t.key" aria-controls="trl-epanel" [attr.aria-selected]="tab() === t.key" [attr.tabindex]="tab() === t.key ? 0 : -1" (click)="tab.set(t.key)">{{ t.label }}</button>
      }
    </div>
    <div id="trl-epanel" role="tabpanel" class="trl-stack" [attr.aria-labelledby]="'trl-etab-' + tab()">
      @if (tab() === 'numbers') {
        <p class="trl-note">Udyam and Startup India are not connected yet, so an officer looks each number up on the register's own website and records what it says.</p>
        <pj-work-register [spec]="numbers()" [api]="trl.forms" />
      } @else {
        @if (canManage()) {
          <section class="trl-card" aria-labelledby="trl-win-h">
            <div class="trl-card-head">
              <div><h2 id="trl-win-h" class="trl-h">Files to and from the state</h2><p class="trl-note">Load the file the state's portal gives you, as CSV or JSON. Send back the status file after deciding.</p></div>
              <div class="trl-foot">
                <label class="pj-btn pj-btn-main trl-file-btn"><app-icon name="ri-upload-2-line" [size]="18"></app-icon> {{ busy() ? 'Loading…' : 'Load applications' }}<input type="file" accept=".csv,.json,text/csv,application/json" [disabled]="busy()" (change)="load($event)" /></label>
                <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy() || !toSend()" (click)="status()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download the status file{{ toSend() ? ' (' + toSend() + ')' : '' }}</button>
              </div>
            </div>
            <details class="trl-fold"><summary>What the file holds</summary>
              <div class="pj-table-wrap"><table class="pj-table"><caption class="pj-sr-only">Columns of the file</caption><thead><tr><th scope="col">Column</th><th scope="col">What it holds</th><th scope="col">Needed</th></tr></thead>
                <tbody>@for (g of guide(); track g.name) { <tr><th scope="row"><span class="pj-mono">{{ g.name }}</span></th><td>{{ g.text }}</td><td>{{ g.needed ? 'Yes' : 'Optional' }}</td></tr> }</tbody></table></div>
            </details>
            @if (said()) { <p [class]="loaded()?.opened?.length === 0 && loaded()?.problems?.length ? 'trl-note' : 'trl-done'" role="status">{{ said() }}</p> }
            @if (loaded()?.problems?.length) {
              <div class="trl-problem" role="alert"><b>These rows were left out:</b><ul class="trl-reasons">@for (p of loaded()!.problems; track p.row) { <li>Row {{ p.row }}{{ p.windowRef ? ', ' + p.windowRef : '' }}: {{ p.why }}</li> }</ul></div>
            }
            @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          </section>
        }
        <pj-work-register [spec]="window()" [api]="trl.forms" />
      }
    </div>
  `,
})
export class TrlEnterprisesComponent {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  readonly trl = inject(TrlService);
  private register = viewChild(WorkRegisterComponent);
  readonly tabs = [{ key: 'numbers', label: 'Registration numbers' }, { key: 'window', label: 'State single window' }] as const;
  readonly tab = signal<'numbers' | 'window'>('numbers');
  readonly busy = signal(false);
  readonly said = signal('');
  readonly problem = signal('');
  readonly loaded = signal<Loaded | null>(null);
  readonly canManage = computed(() => this.access().permissions.includes('enterprise.manage'));
  readonly toSend = computed(() => this.register()?.page()?.toSend ?? 0);

  /** The file's columns, with the words this city knows for the kind and the size. */
  readonly guide = computed(() => {
    const page = this.register()?.page() as { kinds?: Word[]; scales?: Word[] } | null | undefined;
    const words = (list?: Word[]) => (list?.length ? `: ${list.map((w) => `${w.code} (${w.name})`).join(', ')}` : '');
    return WINDOW_GUIDE.map((g) => ({ ...g, needed: windowNeeds(g.name), text: g.text + (g.name === 'kind' ? words(page?.kinds) : g.name === 'scale' ? words(page?.scales) : '') }));
  });

  readonly numbers = computed<RegisterSpec<TrlEnterpriseRow>>(() => ({
    path: '/enterprises', label: 'Enterprises', one: 'enterprise', many: 'enterprises', placeholder: 'Name, number, licence or application', icon: 'ri-building-4-line', exports: true,
    emptyHeading: 'No enterprise here', emptyText: 'Applicants say whether they are an industry, a startup or a home business when they apply.',
    id: (e) => e.id, title: (e) => e.name, stateHead: 'Number', tag: (e) => ({ tone: { FOUND: 'done', NOT_FOUND: 'problem', PENDING: 'pending', NONE: 'neutral' }[e.checkState] as 'done', text: e.checkText }),
    groups: [{ value: 'PENDING', text: 'To look up', count: (p) => p.waiting }, { value: 'FOUND', text: 'Found' }, { value: 'NOT_FOUND', text: 'Not found' }, { value: '', text: 'All' }],
    columns: [
      { head: 'Enterprise', text: (e) => e.name, note: (e) => e.licenceNo || e.applicationNo || '', noteHead: 'Licence or application' }, { head: 'Kind', text: (e) => e.kindName, note: (e) => e.scaleName || '', noteHead: 'Size', from: 'md' },
      { head: 'Registration', text: (e) => e.number || 'Not given', note: (e) => e.register || '', noteHead: 'Register' }, { head: 'No routine visits until', text: (e) => (e.noVisitsUntil ? dateText(e.noVisitsUntil) : ''), from: 'lg' },
    ],
    facts: (e) => [...fact('Kind', e.kindName), ...fact('Size', e.scaleName), ...fact(`${e.register} number`, e.number, true), ...fact('Looked up on', e.checkedOn ? dateText(e.checkedOn) : ''), ...fact('Note', e.note),
      ...fact('How it was licensed', e.selfCertified ? 'On its own word, when it paid' : ''), ...fact('No routine visits until', e.noVisitsUntil ? dateText(e.noVisitsUntil) : ''), ...fact('Application', e.applicationNo, true), ...fact('Licence', e.licenceNo, true)],
    actions: (e) => [
      ...(this.canManage() && e.checkState === 'PENDING' ? [{ text: 'It is in the register', ask: () => numberAsk(e, true) }, { text: 'It is not there', danger: true, ask: () => numberAsk(e, false) }] : []),
      ...(e.licenceNo ? [{ text: 'Open the trade', run: () => this.navigate.emit(`trades/${e.licenceNo}`) }] : e.applicationNo ? [{ text: 'Open the application', run: () => this.navigate.emit(`applications/${e.applicationNo}`) }] : []),
    ],
  }));

  readonly window = computed<RegisterSpec<TrlWindowRow>>(() => ({
    path: '/single-window', label: 'Single window applications', one: 'application', many: 'applications', placeholder: 'State number, application or name', icon: 'ri-government-line', exports: true,
    emptyHeading: 'No application from the state yet', emptyText: 'Load the file the state’s portal gives you.',
    id: (w) => w.windowRef, title: (w) => w.name, tag: (w) => (w.late ? { tone: 'problem', text: 'Late' } : { tone: appStatusOf(w.status).tone, text: w.statusText }),
    columns: [
      { head: 'Enterprise', text: (w) => w.name, note: (w) => w.applicant, noteHead: 'Applicant' }, { head: 'State number', text: (w) => w.windowRef, note: (w) => w.applicationNo, noteHead: 'Application' },
      { head: 'Came on', text: (w) => dateText(w.receivedOn), from: 'lg' }, { head: 'Decide by', text: (w) => dateText(w.decideBy) }, { head: 'Told to the state', text: (w) => (w.toSend ? 'Not yet' : 'Yes'), from: 'md' },
    ],
    facts: () => [], opens: (w) => this.navigate.emit(`applications/${w.applicationNo}`),
  }));

  tabKey(event: KeyboardEvent): void {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const next = this.tab() === 'numbers' ? 'window' : 'numbers';
    this.tab.set(next);
    document.getElementById(`trl-etab-${next}`)?.focus();
  }

  private start(): void {
    this.said.set('');
    this.problem.set('');
    this.loaded.set(null);
  }

  async load(event: Event): Promise<void> {
    const box = event.target as HTMLInputElement;
    const file = box.files?.[0];
    if (!file) return;
    this.start();
    const rows = windowRows(await file.text());
    box.value = '';
    if (typeof rows === 'string') return this.problem.set(rows);
    if (rows.length > 500) return this.problem.set(`The file holds ${plural(rows.length, 'application')}. Load 500 or fewer at a time.`);
    this.busy.set(true);
    this.trl.post<Loaded>('/single-window/load', { rows }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.loaded.set(r);
        this.said.set(r.message);
        this.register()?.list.reload();
      },
      error: (e) => this.fail(e),
    });
  }

  status(): void {
    this.start();
    this.busy.set(true);
    this.trl.post<{ rows: TrlWindowRow[]; message: string }>('/single-window/status').subscribe({
      next: (r) => {
        this.busy.set(false);
        downloadCsv(`Single window status ${new Date().toLocaleDateString('en-CA')}`, r.rows as any[], ['windowRef', 'applicationNo', 'status', 'statusText', 'licenceNo'].map((key) => ({ key, label: key })));
        this.said.set(`${r.message} It is in your downloads.`);
        this.register()?.list.load();
      },
      error: (e) => this.fail(e),
    });
  }

  private fail(e: unknown): void {
    this.busy.set(false);
    this.problem.set(errorText(e));
  }
}
