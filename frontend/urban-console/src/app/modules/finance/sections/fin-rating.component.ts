import { Component, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { ErrorStateComponent, PjTone, SkeletonComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { saveBlob, signed } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const STATUS: Record<string, { tone: PjTone; text: string }> = {
  IN_PROGRESS: { tone: 'pending', text: 'In progress' }, RATED: { tone: 'done', text: 'Rated' }, CLOSED: { tone: 'neutral', text: 'Closed' },
};
const KIND: Record<string, string> = { INITIAL: 'First rating', SURVEILLANCE: 'Surveillance' };

/** Credit rating readiness (FIN-F28): the data pack from the books, rating exercises and the agency's queries. */
@Component({
  selector: 'app-fin-rating',
  standalone: true,
  imports: [IconComponent, ErrorStateComponent, SkeletonComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of credit rating" />
      @if (tab() === 'exercises' && can('rating.manage')) { <button type="button" class="pj-btn pj-btn-main" (click)="start()"><app-icon name="ri-add-line" [size]="18"></app-icon> Start a rating</button> }
      @if (tab() === 'pack') { <button type="button" class="pj-btn pj-btn-main" (click)="download()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download the pack</button> }
    </div>
    @if (tab() === 'exercises') {
      <app-fin-table [register]="list" [columns]="columns" label="Rating exercises" placeholder="Number, agency or rating" one="exercise" many="exercises" icon="ri-award-line"
        emptyHeading="No rating exercises" (chosen)="openRecord('/ratings/' + $event.id)" />
    } @else if (pack(); as p) {
      <span class="fin-note">Figures from the books, registers and modules as they stand on {{ date(p.asOf) }}. Amounts are in rupees.</span>
      @for (s of p.sections; track s.key) {
        <div class="pj-table-wrap">
          <table class="pj-table">
            <caption class="fin-caption">{{ s.title }}@if (s.note) { <span class="fin-note">{{ s.note }}</span> }</caption>
            <thead><tr>@for (c of s.columns; track $index) { <th scope="col" [class.pj-num]="numeric(s, $index)">{{ c }}</th> }</tr></thead>
            <tbody>
              @for (row of s.rows; track $index) { <tr>@for (v of row; track $index) { <td [class.pj-num]="numeric(s, $index)">{{ cell(v) }}</td> }</tr> }
              @empty { <tr><td [attr.colspan]="s.columns.length">Nothing to report.</td></tr> }
            </tbody>
          </table>
        </div>
      }
    } @else if (broken()) {
      <pj-error-state heading="We could not build the pack" (retry)="loadPack()" />
    } @else {
      <pj-skeleton shape="block" height="20rem" />
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinRatingComponent extends FinRegisterScreen {
  readonly tabs = [{ id: 'exercises', label: 'Rating exercises' }, { id: 'pack', label: 'Data pack' }];
  readonly tab = signal('exercises');
  readonly pack = signal<any>(null);
  readonly broken = signal(false);
  readonly list = this.register('/ratings');
  readonly columns: FinColumn[] = [
    { head: 'Agency', text: (r) => r.agency, sub: (r) => `${r.number} · ${KIND[r.kind]} · asked ${this.date(r.requestedOn)}` },
    { head: 'Rating', text: (r) => (r.rating ? `${r.rating}, ${r.outlook}` : '—') },
    { head: 'Next review', hide: 'md', text: (r) => (r.reviewDue ? this.date(r.reviewDue) : '—') },
    { head: 'Queries', num: true, hide: 'lg', text: (r) => (r.unanswered ? `${r.unanswered} of ${r.queries} open` : String(r.queries)) },
    { head: 'Status', tag: (r) => (r.overdue ? { tone: 'problem', text: 'Answer overdue' } : r.reviewLate ? { tone: 'problem', text: 'Review due' } : STATUS[r.status]) },
  ];

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'exercises' ? this.list.load() : this.loadPack()));
    });
  }

  refresh(): void {
    if (this.tab() === 'exercises') this.list.load();
    else this.loadPack();
  }

  loadPack(): void {
    this.broken.set(false);
    this.pack.set(null);
    this.fin.get('/rating/pack').subscribe({ next: (p) => this.pack.set(p), error: (e) => { this.broken.set(true); this.failed(e); } });
  }

  /** A column after the first is lined up as figures when its cells are amounts or begin like one. */
  numeric(section: any, index: number): boolean {
    return index > 0 && section.rows.length > 0 && section.rows.every((r: any[]) => typeof r[index] === 'number' || /^[-−]?\d|^—$|^No data$/.test(r[index]));
  }

  cell(value: string | number): string {
    return typeof value === 'number' ? signed(value) : value;
  }

  download(): void {
    this.fin.download('/rating/pack/export').subscribe({ next: (b) => saveBlob(b, 'rating-pack.csv'), error: (e) => this.failed(e) });
  }

  start(): void {
    this.openForm({
      heading: 'Start a rating exercise', submit: 'Start',
      fields: [
        { key: 'agency', label: 'Rating agency' }, { key: 'kind', label: 'Kind', type: 'select', options: [{ value: 'INITIAL', label: 'First rating' }, { value: 'SURVEILLANCE', label: 'Surveillance' }] },
        { key: 'requestedOn', label: 'Asked on', type: 'date', max: this.today },
      ],
      values: { requestedOn: this.today },
      send: (v) => this.post('/ratings', v), done: (r: any) => `${r.number} is started.`,
    });
  }

  readonly describe = (r: any): FinRecord => ({
    heading: r.number, tag: STATUS[r.status],
    rows: [
      { label: 'Agency', value: r.agency }, { label: 'Kind', value: KIND[r.kind] }, { label: 'Asked on', value: this.date(r.requestedOn) },
      { label: 'Pack sent', value: r.packSentOn ? this.date(r.packSentOn) : 'Not yet' },
      ...(r.rating ? [{ label: 'Rating', value: `${r.rating}, outlook ${r.outlook}, ${this.date(r.ratedOn)}` }] : []),
      ...(r.reviewDue ? [{ label: 'Next review', value: this.date(r.reviewDue) }] : []),
    ],
    lists: [{ title: plural(r.list.length, 'query', 'queries') + ' from the agency', empty: 'No queries.', items: r.list.map((q: any) => ({
      title: q.question, sub: `Asked ${this.date(q.askedOn)}${q.dueOn ? ', answer by ' + this.date(q.dueOn) : ''}${q.answer ? ' · Answered ' + this.date(q.answeredOn) + ': ' + q.answer : ''}`,
      tag: q.answer ? { tone: 'done' as const, text: 'Answered' } : { tone: 'pending' as const, text: 'To answer' },
      actions: q.canAnswer ? [{ label: 'Answer', ask: 'Answer', run: (answer: string) => this.post(`/rating-queries/${q.id}/answer`, { answer }) }] : [],
    })) }],
    actions: [
      ...(r.can.send ? [{ label: r.packSentOn ? 'Keep the pack again' : 'Keep the pack as sent', main: !r.packSentOn, run: () => this.post(`/ratings/${r.id}/pack`) }] : []),
      ...(r.can.result ? [{ label: 'Record the rating', main: true, open: () => this.result(r) }] : []),
      ...(r.can.ask ? [{ label: 'Add a query', open: () => this.openForm({
        heading: 'Query from the agency', submit: 'Add',
        fields: [{ key: 'askedOn', label: 'Asked on', type: 'date', max: this.today }, { key: 'question', label: 'Question', type: 'textarea' }, { key: 'dueOn', label: 'Answer by', type: 'date', optional: true }],
        values: { askedOn: this.today }, send: (v) => this.post(`/ratings/${r.id}/queries`, v), done: () => 'The query is recorded.',
      }) }] : []),
      ...(r.packSentOn ? [{ label: 'Download sent pack', download: { path: `/ratings/${r.id}/pack/export`, name: `${r.number}-pack.csv` } }] : []),
      ...(r.can.close ? [{ label: 'Close the exercise', run: () => this.post(`/ratings/${r.id}/close`) }] : []),
    ],
  });

  private result(r: any): void {
    this.openForm({
      heading: 'Record the rating', submit: 'Record', note: r.agency,
      fields: [{ key: 'rating', label: 'Rating' }, { key: 'outlook', label: 'Outlook' }, { key: 'ratedOn', label: 'Rated on', type: 'date', max: this.today }, { key: 'reviewDue', label: 'Next review', type: 'date', optional: true }],
      values: { ratedOn: this.today, outlook: 'Stable' },
      send: (v) => this.post(`/ratings/${r.id}/result`, v), done: () => 'The rating is recorded.',
    });
  }
}
