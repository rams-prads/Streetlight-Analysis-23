import { Component, computed, input } from '@angular/core';
import { Page, PtxAccess } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PJ_UI, PjSummaryRow, PjTone } from '../../../shared/ui';
import { PjRegister, RegisterFilters } from '../../../shared/ui/register';

/** One column of a list: its text, a quieter second line, or a status tag. The first column opens the record. */
export interface PtxColumn<T> {
  head: string;
  text?: (row: T) => string;
  sub?: (row: T) => string;
  tag?: (row: T) => PtxTagText;
  num?: boolean;
  /** Left out on screens narrower than this. */
  from?: 'md' | 'lg';
}

export interface PtxTagText {
  tone: PjTone;
  text: string;
}

/** A filter with fixed choices; '' always means "any". */
export interface PtxChoice {
  key: string;
  label: string;
  any?: string;
  options: { value: string; label: string }[];
}

export const wardChoice = (access: PtxAccess): PtxChoice => ({
  key: 'wardId', label: 'Ward', options: access.wards.map((w) => ({ value: w.wardId, label: `${w.wardNumber} · ${w.wardName}` })),
});

/** The state of a list that reads one address, its filters labelled from their own choices. */
export function ptxList<T>(ptx: PtxService, path: string, choices: PtxChoice[] = [], start: RegisterFilters = {}): PjRegister<T> {
  const filters: RegisterFilters = {};
  const labels: Record<string, (v: string) => string> = {};
  for (const c of choices) {
    filters[c.key] = start[c.key] ?? '';
    labels[c.key] = (v) => (c.key === 'wardId' ? 'Ward ' : '') + (c.options.find((o) => o.value === v)?.label || v);
  }
  return new PjRegister<T>((q) => ptx.get<Page<T>>(path, q), filters, labels);
}

/**
 * A Property Tax list as every one of them looks (PUROJAS spec 7.2): search and filters, the table with its pages, and the
 * record panel for the chosen row. Buttons for the bar go in `listBar`, the panel's own content and buttons in `panel` and
 * `panelFoot`.
 */
@Component({
  selector: 'app-ptx-list',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    @let r = list();
    <section class="ptx-register" [attr.aria-label]="label()">
      <div class="ptx-register-bar">
        <pj-filter-bar [searchLabel]="'Search ' + many()" [placeholder]="placeholder()" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()"
          (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [showFilters]="choices().length > 0" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        <ng-content select="[listBar]"></ng-content>
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          @for (c of choices(); track c.key) {
            <pj-field [label]="c.label">
              <select class="pj-input" (change)="r.setFilter(c.key, $any($event.target).value)">
                <option value="" [selected]="!r.filters()[c.key]">{{ c.any || 'Any' }}</option>
                @for (o of c.options; track o.value) { <option [value]="o.value" [selected]="r.filters()[c.key] === o.value">{{ o.label }}</option> }
              </select>
            </pj-field>
          }
          <div class="ptx-filter-panel-actions">
            <button type="button" class="pj-btn pj-btn-tertiary" (click)="r.clear()">Clear filters</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button>
          </div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state [heading]="'We could not load the ' + many()" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">{{ label() }}, {{ r.total() }} found</caption>
            <thead>
              <tr>
                @for (c of columns(); track c.head) {
                  <th scope="col" [class.pj-num]="c.num" [class.pj-col-md]="c.from === 'md'" [class.pj-col-lg]="c.from === 'lg'">{{ c.head }}</th>
                }
              </tr>
            </thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="r.limit() > 10 ? 10 : r.limit()" [columns]="columns().length" [hideFrom]="hidden()"></tbody>
            } @else {
              <tbody>
                @for (row of r.rows(); track $index) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow() === row">
                    @for (c of columns(); track c.head; let first = $first) {
                      <td [class.pj-num]="c.num" [class.pj-col-md]="c.from === 'md'" [class.pj-col-lg]="c.from === 'lg'">
                        @if (first) { <button type="button" class="pj-row-link" (click)="r.open(row)">{{ c.text!(row) }}</button> }
                        @else if (c.tag) { <pj-tag [tone]="c.tag(row).tone">{{ c.tag(row).text }}</pj-tag> }
                        @else { {{ c.text!(row) || '–' }} }
                        @if (c.sub && c.sub(row); as sub) { <span [class]="first && isNumber(sub) ? 'pj-cell-sub' : 'ptx-cell-note'">{{ sub }}</span> }
                      </td>
                    }
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            @if (r.narrowed()) {
              <pj-empty-state [icon]="icon()" heading="Nothing matches" text="Try other words, or remove a filter.">
                <button type="button" class="pj-btn pj-btn-secondary" (click)="r.clear()">Show all</button>
              </pj-empty-state>
            } @else {
              <pj-empty-state [icon]="icon()" [heading]="emptyHeading() || 'No ' + many() + ' yet'" [text]="emptyText()" />
            }
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="one()" [many]="many()"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="title()" (closed)="r.closePanel()">
      @if (tag(); as t) { <pj-tag pjPanelTag [tone]="t.tone">{{ t.text }}</pj-tag> }
      <ng-content select="[panelLead]"></ng-content>
      <pj-summary-list [rows]="rows()" />
      <ng-content select="[panel]"></ng-content>
      <div pjPanelFoot class="pj-btn-row"><ng-content select="[panelFoot]"></ng-content></div>
    </pj-side-panel>
  `,
})
export class PtxListComponent<T> {
  /** A number under the name is set in the number typeface; an address is not. */
  readonly isNumber = (text: string): boolean => !/\s/.test(text);
  readonly list = input.required<PjRegister<T>>();
  readonly label = input.required<string>();
  readonly columns = input.required<PtxColumn<T>[]>();
  readonly choices = input<PtxChoice[]>([]);
  readonly placeholder = input('Number, property or address');
  readonly one = input.required<string>();
  readonly many = input.required<string>();
  readonly icon = input('ri-file-list-3-line');
  readonly emptyHeading = input('');
  readonly emptyText = input('');
  /** The record panel: its title, tag and facts for a row. */
  readonly heading = input.required<(row: T) => string>();
  readonly panelTag = input<((row: T) => PtxTagText) | null>(null);
  readonly facts = input.required<(row: T) => PjSummaryRow[]>();

  readonly title = computed(() => this.of((r) => this.heading()(r)) || '');
  readonly tag = computed(() => this.of((r) => this.panelTag()?.(r) || null));
  readonly rows = computed(() => this.of((r) => this.facts()(r)) || []);
  readonly hidden = computed(() => {
    const at = (size: 'md' | 'lg') => this.columns().map((c, i) => (c.from === size ? i : -1)).filter((i) => i >= 0);
    return { md: at('md'), lg: at('lg') };
  });

  private of<R>(read: (row: T) => R): R | null {
    const row = this.list().panelRow();
    return row ? read(row) : null;
  }
}

/** A summary row, or nothing when there is no value. */
export function fact(label: string, value: string | number | null | undefined, mono = false): PjSummaryRow[] {
  return value === null || value === undefined || value === '' ? [] : [{ label, value: String(value), mono }];
}

/** Where a record is: the property number, address and ward every such panel starts with. */
export function placeFacts(r: { upin: string | null; address: string | null; wardNumber: number | null }): PjSummaryRow[] {
  return [...fact('Property number', r.upin, true), ...fact('Address', r.address), ...fact('Ward', r.wardNumber)];
}
