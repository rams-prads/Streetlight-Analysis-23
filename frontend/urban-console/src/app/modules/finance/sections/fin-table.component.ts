import { Component, computed, input, output } from '@angular/core';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjRegister, PjTone, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';

export interface FinColumn {
  head: string;
  text?: (row: any) => string;
  /** A second, quieter line. */
  sub?: (row: any) => string;
  tag?: (row: any) => { tone: PjTone; text: string } | null;
  num?: boolean;
  hide?: 'md' | 'lg';
}

/** A register drawn from a list of columns: search, table, empty and failed states, and paging. The first column opens a row. */
@Component({
  selector: 'app-fin-table',
  standalone: true,
  imports: [FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, TagComponent],
  template: `
    @let r = register();
    <section class="ptx-register" [attr.aria-label]="label()">
      <pj-filter-bar [searchLabel]="'Search ' + many()" [placeholder]="placeholder()" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      @if (r.failed()) {
        <pj-error-state [heading]="'We could not load the ' + many()" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">{{ label() }}, {{ r.total() }}</caption>
            <thead><tr>@for (c of columns(); track c.head) { <th scope="col" [class.pj-num]="c.num" [class.pj-col-md]="c.hide === 'md'" [class.pj-col-lg]="c.hide === 'lg'">{{ c.head }}</th> }</tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="4" [columns]="columns().length" [hideFrom]="hidden()"></tbody>
            } @else {
              <tbody>
                @for (row of r.rows(); track $index) {
                  <tr [class.pj-row]="clickable()" [class.selected]="r.panelOpen() && r.panelRow() === row">
                    @for (c of columns(); track c.head; let first = $first) {
                      <td [class.pj-num]="c.num" [class.pj-col-md]="c.hide === 'md'" [class.pj-col-lg]="c.hide === 'lg'">
                        @if (c.text) {
                          @if (first && clickable()) { <button type="button" class="pj-row-link" (click)="chosen.emit(row)">{{ c.text(row) }}</button> } @else { {{ c.text(row) }} }
                        }
                        @if (c.tag) { @if (c.tag(row); as t) { <pj-tag [tone]="t.tone">{{ t.text }}</pj-tag> } }
                        @if (c.sub) { @if (c.sub(row); as s) { <span class="fin-note">{{ s }}</span> } }
                      </td>
                    }
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state [icon]="icon()" [heading]="r.narrowed() ? 'Nothing matches' : emptyHeading()" [text]="r.narrowed() ? 'Try different words.' : emptyText()" />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="one()" [many]="many()" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
  `,
})
export class FinTableComponent {
  readonly register = input.required<PjRegister<any, any>>();
  readonly columns = input.required<FinColumn[]>();
  readonly label = input.required<string>();
  readonly placeholder = input('');
  readonly one = input('item');
  readonly many = input('items');
  readonly icon = input('ri-inbox-line');
  readonly emptyHeading = input('Nothing here yet');
  readonly emptyText = input('');
  readonly clickable = input(true);
  readonly chosen = output<any>();

  readonly hidden = computed(() => ({
    md: this.columns().map((c, i) => (c.hide === 'md' ? i : -1)).filter((i) => i >= 0),
    lg: this.columns().map((c, i) => (c.hide === 'lg' ? i : -1)).filter((i) => i >= 0),
  }));
}
