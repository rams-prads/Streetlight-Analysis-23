import { NgTemplateOutlet } from '@angular/common';
import { Component, OnInit, TemplateRef, computed, inject, input, output, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Observable, tap } from 'rxjs';
import { IconComponent } from '../components/icon/icon.component';
import { MiniMapComponent, PJ_UI, PjPage, PjRegister, PjSummaryRow, PjTone } from '../ui';
import { Ask, RegisterApi } from './ask';
import { AskDialogComponent, refusalText } from './ask-dialog.component';

export interface RegisterColumn<T> {
  head: string;
  text: (row: T) => string;
  /** A second, quieter line. */
  note?: (row: T) => string;
  num?: boolean;
  /** Shown from this width on. */
  from?: 'md' | 'lg';
}

export interface RegisterChoice { key: string; label: string; options: { value: string; text: string }[] }

export interface RegisterAction<T> {
  text: string;
  /** The form it opens, or something else to do. */
  ask?: (row: T) => Ask;
  run?: (row: T) => void;
  danger?: boolean;
}

/** Everything one list of records needs: where it comes from, how a row and its record read, and what can be done with each. */
export interface RegisterSpec<T = any> {
  path: string;
  label: string;
  one: string;
  many: string;
  placeholder: string;
  icon: string;
  emptyHeading: string;
  emptyText: string;
  id: (row: T) => string;
  title: (row: T) => string;
  tag: (row: T) => { tone: PjTone; text: string };
  columns: RegisterColumn<T>[];
  /** The buttons above the list, each with how many it holds; `count` reads that from the page's answer. */
  groupKey?: string;
  groups?: { value: string; text: string; count?: (page: any) => number | undefined }[];
  filters?: RegisterChoice[];
  query?: Record<string, any>;
  /** Opens the record elsewhere, in place of the side panel. */
  opens?: (row: T) => void;
  /** Where the full record is read, when the row does not hold all of it. */
  detail?: (row: T) => string;
  facts: (row: T) => PjSummaryRow[];
  photo?: (row: T) => string | null | undefined;
  actions?: (row: T) => RegisterAction<T>[];
  /** Buttons beside the search. */
  add?: { text: string; ask?: () => Ask; run?: () => void }[];
}

/** A row of a record's facts, left out when there is nothing to say. */
export function fact(label: string, value: string | number | null | undefined, mono = false): PjSummaryRow[] {
  return value == null || value === '' || value === '–' ? [] : [{ label, value: String(value), mono }];
}

/**
 * A list of records and the work on them (PUROJAS spec 7.2): search, filters and paging; a row opens its record in the side
 * panel, whose buttons open one form each ({@link Ask}); what was done stays on the page as a message.
 *
 *   <pj-work-register [spec]="spec" [api]="water" />
 */
@Component({
  selector: 'pj-work-register',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, MiniMapComponent, NgTemplateOutlet],
  template: `
    @let s = spec();
    @let r = list;
    @if (notice(); as n) {
      <div [class]="'ptx-alert ptx-notice ' + n.tone" [attr.role]="n.tone === 'error' ? 'alert' : 'status'"><span>{{ n.text }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="notice.set(null)">Dismiss</button></div>
    }
    <section class="ptx-register" [attr.aria-label]="s.label">
      @if (s.groups; as groups) {
        <div class="wr-kinds" role="group" [attr.aria-label]="'Which ' + s.many">
          @for (g of groups; track g.value) { <button type="button" [attr.aria-pressed]="group() === g.value" (click)="r.setFilter(groupKey(), g.value)">{{ g.text }}@if (g.count && page()) { <b>{{ g.count(page()) ?? 0 }}</b> }</button> }
        </div>
      }
      <div class="ptx-register-bar">
        <pj-filter-bar [searchLabel]="'Search ' + s.many" [placeholder]="s.placeholder" [(query)]="r.search" (search)="r.reload()" [filters]="chips()" [showFilters]="!!s.filters?.length" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @for (b of s.add || []; track b.text; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="b.ask ? asking.set(b.ask()) : b.run?.()">@if (first) { <app-icon name="ri-add-line" [size]="18"></app-icon> } {{ b.text }}</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          @for (f of s.filters || []; track f.key) { <pj-field [label]="f.label"><select class="pj-input" (change)="r.setFilter(f.key, $any($event.target).value)"><option value="">Any</option>@for (o of f.options; track o.value) { <option [value]="o.value" [selected]="r.filters()[f.key] === o.value">{{ o.text }}</option> }</select></pj-field> }
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state [heading]="'We could not load the ' + s.many" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">{{ s.label }}, {{ r.total() }} found</caption>
            <thead><tr>@for (c of s.columns; track c.head) { <th scope="col" [class]="cell(c)">{{ c.head }}</th> }<th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="s.columns.length + 1" [hideFrom]="hidden()"></tbody> } @else {
              <tbody>
                @for (row of r.rows(); track $index) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && openId() === s.id(row)">
                    @for (c of s.columns; track c.head; let first = $first) {
                      <td [class]="cell(c)">
                        @if (first) { <button type="button" class="pj-row-link" (click)="open(row)">{{ c.text(row) }}</button> } @else { {{ c.text(row) || '–' }} }
                        @if (c.note?.(row); as note) { <span [class]="first && isNumber(note) ? 'pj-cell-sub' : 'ptx-cell-note'">{{ note }}</span> }
                      </td>
                    }
                    <td><pj-tag [tone]="s.tag(row).tone">{{ s.tag(row).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state [icon]="s.icon" [heading]="r.search().trim() || chips().length ? 'Nothing matches' : s.emptyHeading" [text]="r.search().trim() || chips().length ? 'Try other words, or take off a filter.' : s.emptyText" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="s.one" [many]="s.many" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="record() ? s.title(record()!) : ''" (closed)="r.closePanel()">
      @if (record(); as x) { <pj-tag pjPanelTag [tone]="s.tag(x).tone">{{ s.tag(x).text }}</pj-tag> }
      @if (record(); as x) {
        <pj-summary-list [rows]="facts()" />
        @if (more(); as t) { <ng-container [ngTemplateOutlet]="t" [ngTemplateOutletContext]="{ $implicit: x }" /> }
        @if (r.panelOpen() && place(); as p) { <pj-mini-map [lat]="p.lat" [lng]="p.lng" [label]="'Map of ' + s.title(x)" /> }
      }
      <div pjPanelFoot class="pj-btn-row">
        @for (a of actions(); track a.text; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first && !a.danger" [class.pj-btn-secondary]="!first && !a.danger" [class.pj-btn-danger]="a.danger" (click)="act(a)">{{ a.text }}</button> }
      </div>
    </pj-side-panel>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api()" (closed)="answered($event)" /> }
  `,
  styles: `
    .ptx-notice { margin-bottom: var(--pj-space-4); }
    .wr-kinds { display: flex; flex-wrap: wrap; gap: var(--pj-space-2); margin-bottom: var(--pj-space-3); }
    .wr-kinds button { display: inline-flex; align-items: center; gap: var(--pj-space-2); min-height: var(--pj-touch-min); padding: 0 var(--pj-space-4); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-full); background: var(--pj-surface); color: var(--pj-navy); font: inherit; cursor: pointer; transition: background-color var(--pj-motion-fast) var(--pj-ease), border-color var(--pj-motion-fast) var(--pj-ease); }
    .wr-kinds button:hover { border-color: var(--pj-navy); }
    .wr-kinds button[aria-pressed='true'] { background: var(--pj-selected); border-color: var(--pj-teal-ink); font-weight: var(--pj-weight-bold); }
    .wr-kinds button:focus-visible { outline: var(--pj-focus-ring); outline-offset: 2px; }
    .wr-kinds b { font-variant-numeric: tabular-nums; }
  `,
})
export class WorkRegisterComponent<T = any> implements OnInit {
  readonly spec = input.required<RegisterSpec<T>>();
  readonly api = input.required<RegisterApi>();
  /** More about the open record, under its facts. */
  readonly more = input<TemplateRef<{ $implicit: T }> | null>(null);
  /** A step was saved, with the server's answer. */
  readonly saved = output<any>();
  private route = inject(ActivatedRoute, { optional: true });
  readonly notice = signal<{ tone: 'ok' | 'error'; text: string } | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly page = signal<any>(null);
  private readonly full = signal<T | null>(null);
  readonly list = new PjRegister<T>((q) => this.fetch(q), {});
  readonly record = computed<T | null>(() => this.full() || this.list.panelRow());
  readonly openId = computed(() => (this.list.panelRow() ? this.spec().id(this.list.panelRow()!) : ''));
  readonly facts = computed(() => (this.record() ? this.spec().facts(this.record()!) : []));
  readonly actions = computed(() => (this.record() ? this.spec().actions?.(this.record()!) || [] : []));
  readonly groupKey = computed(() => this.spec().groupKey || 'state');
  /** Record numbers are set in the fixed-width face; words are not. */
  readonly isNumber = (note: string) => !/[a-z]{2}/.test(note);
  readonly group = computed(() => this.list.filters()[this.groupKey()] ?? '');
  readonly place = computed(() => {
    const x = this.record() as any;
    // a record with a shape shows its own map
    return !x?.geometry && x?.latitude != null && x?.longitude != null ? { lat: x.latitude as number, lng: x.longitude as number } : null;
  });
  readonly hidden = computed(() => {
    const at = (w: string) => this.spec().columns.map((c, i) => (c.from === w ? i : -1)).filter((i) => i >= 0);
    return { md: at('md'), lg: at('lg') };
  });

  ngOnInit(): void {
    const s = this.spec();
    const f: Record<string, string> = Object.fromEntries((s.filters || []).map((x) => [x.key, '']));
    if (s.groups) f[this.groupKey()] = s.groups[0].value;
    this.list.filters.set(f);
    const asked = this.route?.snapshot.queryParamMap.get('search');
    if (asked) {
      this.list.search.set(asked);
      if (s.groups?.some((g) => g.value === '')) this.list.filters.update((x) => ({ ...x, [this.groupKey()]: '' }));
    }
    // a list opened from the home page starts on the group asked for
    const group = this.route?.snapshot.queryParamMap.get(this.groupKey());
    if (s.groups?.some((g) => g.value === group)) this.list.filters.update((x) => ({ ...x, [this.groupKey()]: group! }));
    this.list.load();
  }

  private fetch(q: Record<string, any>): Observable<PjPage<T>> {
    return this.api().get<PjPage<T>>(this.spec().path, { ...this.spec().query, ...q }).pipe(tap((p) => this.page.set(p)));
  }

  /** The filters that are on, by their words; the buttons above say which group it is. */
  chips() {
    const f = this.list.filters();
    return (this.spec().filters || []).filter((x) => f[x.key]).map((x) => ({ id: x.key, label: x.options.find((o) => o.value === f[x.key])?.text || f[x.key] }));
  }

  cell(c: RegisterColumn<T>): string {
    return [c.num ? 'pj-num' : '', c.from ? `pj-col-${c.from}` : ''].join(' ').trim();
  }

  open(row: T): void {
    if (this.spec().opens) return this.spec().opens!(row);
    this.full.set(null);
    this.list.open(row);
    const path = this.spec().detail?.(row);
    if (!path) return;
    this.api().get<T>(path).subscribe({
      next: (x) => { if (this.list.panelRow() === row) this.full.set(x); },
      error: (e) => { this.list.closePanel(); this.notice.set({ tone: 'error', text: `The record could not be opened: ${refusalText(e)}` }); },
    });
  }

  act(a: RegisterAction<T>): void {
    const x = this.record()!;
    this.list.closePanel();
    if (a.ask) this.asking.set(a.ask(x));
    else a.run?.(x);
  }

  answered(done: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.say(done.text);
    this.list.load();
    this.saved.emit(done.answer);
  }

  say(text: string, tone: 'ok' | 'error' = 'ok'): void {
    this.notice.set({ tone, text });
  }
}
