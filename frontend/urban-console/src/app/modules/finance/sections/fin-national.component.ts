import { Component, OnInit, computed, effect, input, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { EmptyStateComponent, FieldComponent, PjTone, SkeletonComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinNationalSetupComponent } from '../dialogs/national-setup/fin-national-setup.component';
import { errorText, saveBlob, signed } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';

const FILING: Record<string, { tone: PjTone; text: string }> = {
  SENT: { tone: 'pending', text: 'Waiting for the answer' }, ACCEPTED: { tone: 'done', text: 'Accepted' }, RETURNED: { tone: 'problem', text: 'Returned' },
};
const NOW = 'now';
const TYPE_ORDER = [['INCOME', 'Income'], ['EXPENSE', 'Expenditure'], ['LIABILITY', 'Municipal fund and liabilities'], ['ASSET', 'Assets']] as const;

/** The three steps to the national platform, and which one the accounts are at. */
export function nationalSteps(published: boolean, state: string | null): { text: string; at: 'done' | 'now' | 'later' }[] {
  const sent = state === 'SENT' || state === 'ACCEPTED';
  return [
    { text: 'Published by the city', at: published ? 'done' : 'now' },
    { text: 'Sent to the platform', at: sent ? 'done' : published ? 'now' : 'later' },
    { text: 'Accepted', at: state === 'ACCEPTED' ? 'done' : state === 'SENT' ? 'now' : 'later' },
  ];
}

/** Accounts for the national platform (FIN-FR-027): the file under the national heads, what stops it, and each time it was sent. */
@Component({
  selector: 'app-fin-national',
  standalone: true,
  imports: [IconComponent, TagComponent, FieldComponent, SkeletonComponent, EmptyStateComponent, PtxOutcomeComponent, FinPanelsComponent, FinNationalSetupComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (choices(); as list) {
        <div class="fin-switches">
          <pj-field label="Accounts">
            <select class="pj-input" (change)="chosen.set($any($event.target).value)">@for (p of list; track p.id) { <option [value]="p.id" [selected]="p.id === chosen()">{{ p.name }}</option> }</select>
          </pj-field>
          @if (view(); as v) {
            <ol class="fo-steps" aria-label="Steps">@for (s of steps(); track s.text) { <li [class.fo-done]="s.at === 'done'" [class.fo-now]="s.at === 'now'" [attr.aria-current]="s.at === 'now' ? 'step' : null">
              <app-icon [name]="s.at === 'done' ? 'ri-checkbox-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="18"></app-icon> {{ s.text }}</li> }</ol>
          }
        </div>
        @if (view(); as v) {
          <div class="fo-file">
            @if (v.file; as f) {
              <div class="pj-table-wrap">
                <table class="pj-table fin-statement">
                  <caption class="fin-caption">{{ now() ? 'What the platform would receive if ' + f.yearCode + ' ended today' : 'What the platform receives: ' + f.kindName.toLowerCase() + ' of ' + f.yearCode }}</caption>
                  <thead><tr><th scope="col">National head</th><th scope="col" class="pj-num">This year</th><th scope="col" class="pj-num pj-col-md">Year before</th></tr></thead>
                  @for (g of groups(); track g.key) {
                    <tbody>
                      <tr class="fin-group"><th scope="colgroup" colspan="3">{{ g.label }}</th></tr>
                      @for (r of g.rows; track r.code) { <tr><td>{{ r.name }} <span class="fin-note">{{ r.code }}</span></td><td class="pj-num">{{ signed(r.current) }}</td><td class="pj-num pj-col-md">{{ signed(r.previous) }}</td></tr> }
                      <tr class="fin-total"><td>Total {{ g.label.toLowerCase() }}</td><td class="pj-num">{{ signed(f.totals[g.key]) }}</td><td class="pj-num pj-col-md"></td></tr>
                    </tbody>
                  }
                </table>
              </div>
            } @else { <div class="ptx-home-panel"><pj-empty-state icon="ri-external-link-line" heading="Published elsewhere" [text]="'These accounts were not made from these books, so there is no file.' + (v.can.send ? ' You can still record that they were sent.' : '')" /></div> }
            <aside class="ptx-home-panel fin-pad" aria-label="Sending it">
              @if (v.file?.sample) { <p class="fin-problem">The accounts use the sample chart. Do not send this file to the real platform.</p> }
              @if (v.file?.problems?.length) {
                <b>Before it can be sent</b>
                <ul class="fo-problems">@for (p of v.file.problems; track p) { <li>{{ p }}</li> }</ul>
              }
              @if (now()) { <p class="fin-note">This is only a look ahead. Prepare and publish the accounts after the year ends, then send them from here.</p> }
              @if (v.can.send) { <p class="fin-note">The platform is not connected. {{ v.file ? 'Download the file, upload it there' : 'Send the accounts there' }}, then record the number it gives.</p> }
              <div class="pj-btn-row">
                @if (v.file && !v.file.problems.length && !now()) { <button type="button" class="pj-btn" [class.pj-btn-main]="v.can.send" [class.pj-btn-secondary]="!v.can.send" (click)="download('/publications/' + v.id + '/national/export', v)"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download the file</button> }
                @if (v.can.send) { <button type="button" class="pj-btn pj-btn-secondary" (click)="send(v)">Record that it was sent</button> }
                @if (v.can.answer) { <button type="button" class="pj-btn pj-btn-main" (click)="answer(v)">Record the answer</button> }
              </div>
              @if (v.filings.length) {
                <h3 class="fin-subhead">Each time it was sent</h3>
                <ul class="fin-panel-lines">
                  @for (f of v.filings; track f.id) {
                    <li><div><b>{{ f.reference }}</b><span class="fin-note">Sent {{ date(f.sentOn) }} by {{ who(f.sentBy) }}</span>
                      @if (f.answeredOn) { <span class="fin-note">{{ filing[f.status].text }} {{ date(f.answeredOn) }}@if (f.reason) {: {{ f.reason }} }</span> }
                      @if (f.hasFile) { <button type="button" class="pj-link" (click)="download('/national-filings/' + f.id + '/export', v)">The file as it was sent</button> }</div>
                      <pj-tag [tone]="filing[f.status].tone">{{ filing[f.status].text }}</pj-tag></li>
                  }
                </ul>
              }
              @if (v.can.setup) { <div><button type="button" class="pj-link" (click)="setupOpen.set(true)">City code and heads</button></div> }
            </aside>
          </div>
        } @else if (!outcome()) { <pj-skeleton shape="block" height="20rem" /> }
    } @else if (!outcome()) { <pj-skeleton shape="block" height="20rem" /> }
    <app-fin-national-setup [open]="setupOpen()" (closed)="setupOpen.set(false)" (saved)="setupOpen.set(false); saved('The national platform settings are saved.')" />
    <app-fin-panels [screen]="this" />
  `,
})
export class FinNationalComponent extends FinRegisterScreen implements OnInit {
  /** Accounts to open on, from the list of accounts. */
  readonly start = input('');
  readonly choices = signal<any[] | null>(null);
  readonly chosen = signal('');
  /** The running year, looked at before it ends. */
  readonly now = computed(() => this.chosen() === NOW);
  readonly view = signal<any>(null);
  readonly setupOpen = signal(false);
  readonly filing = FILING;
  readonly steps = computed(() => nationalSteps(this.choices()?.find((p) => p.id === this.chosen())?.status === 'PUBLISHED', this.view()?.state));
  readonly groups = computed(() => TYPE_ORDER.map(([key, label]) => ({ key, label, rows: (this.view()?.file?.rows ?? []).filter((r: any) => r.headType === key) })).filter((g) => g.rows.length));
  signed = signed;
  private request = 0;

  constructor() {
    super();
    effect(() => {
      const id = this.chosen();
      untracked(() => {
        this.view.set(null);
        if (id) this.refresh();
      });
    });
  }

  ngOnInit(): void {
    this.fin.get<{ items: any[] }>('/publications', { limit: 100 }).subscribe({
      next: (p) => {
        const list = [...p.items.filter((x) => x.status !== 'WITHDRAWN').map((x) => ({ ...x, name: `${x.yearCode}, ${x.kindName.toLowerCase()}` })), { id: NOW, name: 'This year so far' }];
        this.choices.set(list);
        this.chosen.set((list.find((x) => x.id === this.start()) ?? list.find((x) => x.status === 'PUBLISHED' && !x.elsewhere) ?? list[list.length - 1]).id);
      },
      error: (e) => this.failed(e),
    });
  }

  refresh(): void {
    const id = ++this.request;
    this.fin.get(this.now() ? '/national-preview' : `/publications/${this.chosen()}/national`).subscribe({ next: (v) => { if (id === this.request) this.view.set(v); }, error: (e) => this.failed(e) });
  }

  download(path: string, v: any): void {
    this.fin.download(path).subscribe({ next: (b) => saveBlob(b, `national-${v.yearCode}.csv`), error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }) });
  }

  send(v: any): void {
    this.openForm({
      heading: 'Record that it was sent', submit: 'Record', note: 'The file is kept exactly as it stands now.',
      fields: [{ key: 'reference', label: 'Number the platform gave' }, { key: 'submittedOn', label: 'Sent on', type: 'date', max: this.today }], values: { submittedOn: this.today },
      send: (x) => this.post(`/publications/${v.id}/national`, x), done: () => 'Recorded. The accounts are waiting for the platform’s answer.',
    });
  }

  answer(v: any): void {
    this.openForm({
      heading: 'Record the platform’s answer', submit: 'Record',
      fields: [
        { key: 'answer', label: 'The platform', type: 'select', options: [{ value: 'yes', label: 'Accepted the accounts' }, { value: 'no', label: 'Returned them' }] },
        { key: 'answeredOn', label: 'On', type: 'date', max: this.today }, { key: 'reason', label: 'Why they were returned', type: 'textarea', show: (x) => x['answer'] === 'no' },
      ],
      values: { answeredOn: this.today },
      send: (x) => this.post(`/publications/${v.id}/national/answer`, { accepted: x['answer'] === 'yes', answeredOn: x['answeredOn'], reason: x['reason'] ?? null }),
      done: (r: any) => (r.state === 'ACCEPTED' ? 'The accounts are accepted.' : 'Recorded. Correct what was wrong and send them again.'),
    });
  }
}
