import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FinCodeName } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinCodeFormComponent } from '../dialogs/code-form/fin-code-form.component';

/** One list of codes and names (funds, or functions): search, pages, add and rename. */
@Component({
  selector: 'app-fin-code-list',
  standalone: true,
  imports: [IconComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, TagComponent,
    PtxOutcomeComponent, FinCodeFormComponent],
  template: `
    @let r = list;
    <section class="ptx-register" [attr.aria-label]="heading()">
      <div class="ptx-section-head"><h2>{{ heading() }}</h2><span class="ptx-muted">{{ about() }}</span></div>
      <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
      <div class="ptx-register-bar">
        <pj-filter-bar [searchLabel]="'Search ' + path().slice(1)" placeholder="Name or code" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
        @if (canManage()) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="edit(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a {{ noun() }}</button>
        }
      </div>
      @if (r.failed()) {
        <pj-error-state [heading]="'We could not load the ' + path().slice(1)" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">{{ heading() }}, {{ r.total() }}</caption>
            <thead><tr><th scope="col">Name and code</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="4" [columns]="2"></tbody>
            } @else {
              <tbody>
                @for (c of r.rows(); track c.id) {
                  <tr [class.pj-row]="canManage()">
                    <td>
                      @if (canManage()) { <button type="button" class="pj-row-link" (click)="edit(c)">{{ c.name }}</button> } @else { <b>{{ c.name }}</b> }
                      <span class="pj-cell-sub">{{ c.code }}</span>
                    </td>
                    <td><pj-tag [tone]="c.isActive ? 'done' : 'neutral'">{{ c.isActive ? 'In use' : 'Closed' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-safe-2-line" [heading]="r.narrowed() ? 'Nothing matches' : 'None yet'" [text]="about()" />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="noun()" [many]="path().slice(1)"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <app-fin-code-form [open]="formOpen()" [row]="editing()" [noun]="noun()" [path]="path()" (closed)="formOpen.set(false)" (saved)="saved($event)" />
  `,
})
export class FinCodeListComponent implements OnInit {
  readonly path = input.required<string>();
  readonly noun = input.required<string>();
  readonly heading = input.required<string>();
  readonly about = input('');
  readonly canManage = input(false);

  private fin = inject(FinService);
  readonly list = new PjRegister<FinCodeName>((q) => this.fin.get<PjPage<FinCodeName>>(this.path(), q), {});
  readonly editing = signal<FinCodeName | null>(null);
  readonly formOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);

  ngOnInit(): void {
    this.list.limit.set(10);
    this.list.load();
  }

  edit(row: FinCodeName | null): void {
    this.editing.set(row);
    this.formOpen.set(true);
  }

  saved(row: FinCodeName): void {
    this.formOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `${row.code} ${row.name} is saved.` });
    this.list.load();
  }
}
