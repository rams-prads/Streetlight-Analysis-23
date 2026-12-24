import { Component, inject, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TplService } from '../../../core/services/tpl.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { downloadCsv } from '../../property-tax/ptx-utils';

/** Each column of the list, by the words people write over it. */
export const LRS_COLUMNS: { key: string; label: string; also?: string[]; may?: boolean }[] = [
  { key: 'fromNo', label: 'Their number', also: ['number on the portal', 'application number'] }, { key: 'number', label: 'Survey number', also: ['property number', 'land number'] }, { key: 'plotNo', label: 'Plot number', may: true },
  { key: 'areaSqm', label: 'Size (sq m)', also: ['size'] }, { key: 'deedNo', label: 'Sale deed number', also: ['deed number'] }, { key: 'deedOn', label: 'Date of the deed', also: ['deed date'] }, { key: 'value', label: 'Value for each sq m', also: ['value'] },
  { key: 'openSpace', label: 'Open space left (yes or no)', also: ['open space'], may: true }, { key: 'person', label: 'Name', also: ['applicant'] }, { key: 'mobile', label: 'Mobile number', also: ['mobile'] },
];

/** The cells of a CSV file, where a cell in quotes may hold commas and line ends. */
export function cellsOf(text: string): string[][] {
  const rows: string[][] = [[]];
  let cell = '', quoted = false;
  const src = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) { if (c !== '"') cell += c; else if (src[i + 1] === '"') { cell += '"'; i++; } else quoted = false; }
    else if (c === '"' && !cell) quoted = true;
    else if (c === ',' || c === '\n') { rows[rows.length - 1].push(cell.trim()); cell = ''; if (c === '\n') rows.push([]); }
    else cell += c;
  }
  rows[rows.length - 1].push(cell.trim());
  return rows.filter((r) => r.some(Boolean));
}

/** The list as the server reads it, or what is wrong with the file. Days may be written 25-08-2020 or 25/08/2020. */
export function readLrsList(text: string): { rows: Record<string, any>[]; problem: string } {
  const [head, ...lines] = cellsOf(text), plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  if (!head || !lines.length) return { rows: [], problem: 'The file has no lines under its headings.' };
  const at = LRS_COLUMNS.map((c) => head.findIndex((h) => [c.label, ...(c.also || [])].some((w) => plain(w) === plain(h))));
  const lost = LRS_COLUMNS.filter((c, i) => at[i] < 0 && !c.may).map((c) => c.label);
  if (lost.length) return { rows: [], problem: `These headings are missing: ${lost.join(', ')}.` };
  if (lines.length > 500) return { rows: [], problem: `The file has ${lines.length} lines. Send up to 500 at a time.` };
  return {
    problem: '',
    rows: lines.map((l) => Object.fromEntries(LRS_COLUMNS.map((c, i) => {
      const v = at[i] < 0 ? '' : l[at[i]] || '';
      if (c.key === 'deedOn') return [c.key, v.replace(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/, (_, d, m, y) => `${y}-${m.padStart(2, '0')}-${d.padStart(2, '0')}`)];
      if (['areaSqm', 'value'].includes(c.key)) return [c.key, v.replace(/[₹,\s]/g, '')];
      return [c.key, c.key === 'openSpace' ? /^(y|yes|true|1)$/i.test(v) : v];
    }))),
  };
}

/** A list of old plots from the state's portal or the sub-registrar. The good lines open as applications; the others are shown with what to change. */
@Component({
  selector: 'app-tpl-lrs-list',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <pj-side-panel [open]="open()" heading="Load a list of old plots" (closed)="open.set(false)">
      <form class="tpl-load" (submit)="$event.preventDefault(); send()" novalidate>
        <p class="ptx-muted">A CSV file, as Excel saves it, with one plot on each line. A plot already here is not opened twice.</p>
        <button type="button" class="pj-link tpl-add" (click)="blank()">Download an empty list with the headings</button>
        <pj-field label="Where it is from"><select class="pj-input" name="source" [(ngModel)]="source"><option value="STATE">The state's portal</option><option value="REGISTRAR">The sub-registrar</option></select></pj-field>
        <pj-field label="File" [error]="fileError()"><input class="pj-input" type="file" accept=".csv,text/csv" (change)="read($any($event.target).files[0])" /></pj-field>
        @if (rows().length) { <p role="status"><b>{{ rows().length }}</b> {{ rows().length === 1 ? 'plot' : 'plots' }} in {{ name() }}</p> }
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        @if (result(); as r) {
          <div class="ptx-alert" [class.ok]="!r.wrong.length" role="status"><div><p>{{ r.message }}</p></div></div>
          @if (r.wrong.length) { <h3>To change in the file</h3><ul class="uch-lines">@for (w of r.wrong; track w.line) { <li><div><b>Line {{ w.line + 1 }}@if (w.number) {, {{ w.number }}}</b><small>{{ w.problem }}</small></div></li> }</ul> }
        }
      </form>
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="send()">Load the list</button><button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">Close</button></div>
    </pj-side-panel>
  `,
})
export class TplLrsListComponent {
  readonly loaded = output<void>();
  private api = inject(TplService);
  readonly open = signal(false);
  readonly busy = signal(false);
  readonly rows = signal<Record<string, any>[]>([]);
  readonly name = signal('');
  readonly fileError = signal('');
  readonly problem = signal('');
  readonly result = signal<{ opened: string[]; wrong: { line: number; number: string; problem: string }[]; message: string } | null>(null);
  source = 'STATE';

  show(): void {
    this.rows.set([]);
    this.result.set(null);
    this.problem.set('');
    this.fileError.set('');
    this.open.set(true);
  }

  blank(): void {
    downloadCsv('Old plots to regularise', [], LRS_COLUMNS.map((c) => ({ key: c.key, label: c.label })));
  }

  async read(f?: File): Promise<void> {
    this.rows.set([]);
    this.result.set(null);
    if (!f) return;
    const r = readLrsList(await f.text());
    this.fileError.set(r.problem);
    this.rows.set(r.rows);
    this.name.set(f.name);
  }

  send(): void {
    if (!this.rows().length) return this.fileError.set(this.fileError() || 'Choose the file');
    this.busy.set(true);
    this.problem.set('');
    this.api.post('/lrs/list', { source: this.source, rows: this.rows() }).subscribe({
      next: (r) => { this.busy.set(false); this.result.set(r); this.rows.set([]); if (r.opened.length) this.loaded.emit(); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }
}
