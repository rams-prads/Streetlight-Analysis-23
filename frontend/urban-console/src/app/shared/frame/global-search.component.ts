import { Component, ElementRef, HostListener, ViewChild, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subject, forkJoin, of } from 'rxjs';
import { catchError, debounceTime, distinctUntilChanged, map, switchMap, tap } from 'rxjs/operators';
import { IconComponent } from '../components/icon/icon.component';
import { GisService } from '../../core/services/gis.service';
import { FinService } from '../../core/services/fin.service';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { SUPER_ADMIN_SECTIONS } from '../../core/models/super-admin.model';
import { FrameContextService } from './frame-context.service';

interface Hit {
  kind: 'property' | 'connection' | 'ward' | 'page' | 'voucher' | 'account';
  label: string;
  sub: string;
  icon: string;
  kindText: string;
  go: () => void;
}

const MIN_CHARS = 2;
const LIMIT = 8;

/**
 * Search in the top bar (spec 4.2). Staff find properties (UPIN, old number, door number, address), water connections
 * (consumer number, name, address) and wards, through the City Map search, which already applies the person's tenant, wards
 * and permissions on the server. The Super Admin finds pages of the administration menu. A field from 1024px; an icon below
 * that opens the field under the bar. Keyboard: arrows move, Enter opens, Escape closes.
 */
@Component({
  selector: 'pj-global-search',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-search', '[class.open]': 'open()' },
  template: `
    <button type="button" class="pj-frame-btn pj-search-toggle" (click)="toggle()" [attr.aria-expanded]="open()"
      [attr.aria-label]="open() ? 'Close search' : 'Search'" [title]="open() ? 'Close search' : 'Search'">
      <app-icon [name]="open() ? 'ri-close-line' : 'ri-search-line'" [size]="22"></app-icon>
    </button>
    <div class="pj-search-box">
      <div class="pj-search-field">
        <app-icon name="ri-search-line" [size]="18"></app-icon>
        <input #field class="pj-search-input" type="search" role="combobox" autocomplete="off" spellcheck="false"
          [attr.aria-label]="placeholder()" [placeholder]="placeholder()" [value]="query()"
          aria-controls="pj-search-results" [attr.aria-expanded]="showList()" aria-autocomplete="list"
          [attr.aria-activedescendant]="showList() && hits().length ? 'pj-search-hit-' + active() : null"
          (input)="onInput($any($event.target).value)" (focus)="focused.set(true)" (keydown)="onKey($event)" />
      </div>
      @if (showList()) {
        <ul class="pj-search-results" id="pj-search-results" role="listbox" [attr.aria-label]="'Results for ' + query()">
          @if (loading() && !hits().length) {
            <li class="pj-search-note" role="presentation">Searching…</li>
          } @else if (!hits().length) {
            <li class="pj-search-note" role="presentation">Nothing found for “{{ query().trim() }}”. Check the spelling, or try a number.</li>
          }
          @for (h of hits(); track $index) {
            <li class="pj-search-result" role="option" [id]="'pj-search-hit-' + $index" [class.active]="$index === active()"
              [attr.aria-selected]="$index === active()" (mousedown)="$event.preventDefault()" (click)="choose(h)" (mouseenter)="active.set($index)">
              <app-icon [name]="h.icon" [size]="20"></app-icon>
              <span class="pj-search-text">
                <span class="pj-search-label">{{ h.label }}</span>
                @if (h.sub) { <span class="pj-search-sub">{{ h.sub }}</span> }
              </span>
              <span class="pj-search-kind">{{ h.kindText }}</span>
            </li>
          }
        </ul>
      }
      <span class="pj-sr-only" aria-live="polite">{{ announcement() }}</span>
    </div>
  `,
})
export class GlobalSearchComponent {
  private gis = inject(GisService);
  private fin = inject(FinService);
  private auth = inject(KeycloakAuthService);
  private router = inject(Router);
  private host = inject(ElementRef<HTMLElement>);
  private ctx = inject(FrameContextService);
  @ViewChild('field') field?: ElementRef<HTMLInputElement>;

  open = signal(false);
  focused = signal(false);
  query = signal('');
  loading = signal(false);
  hits = signal<Hit[]>([]);
  active = signal(0);
  private terms$ = new Subject<string>();

  placeholder = computed(() => {
    if (this.inFinance()) return 'Search vouchers and accounts';
    return this.ctx.isSuperAdmin() ? 'Search administration pages' : 'Search properties, connections, wards';
  });

  private inFinance(): boolean {
    return this.auth.activeModule().code === 'FIN';
  }
  showList = computed(() => this.focused() && this.query().trim().length >= MIN_CHARS);
  announcement = computed(() => {
    if (!this.showList() || this.loading()) return '';
    const n = this.hits().length;
    return n ? `${n} ${n === 1 ? 'result' : 'results'}` : 'No results';
  });

  constructor() {
    this.terms$
      .pipe(
        map((q) => q.trim()),
        debounceTime(250),
        distinctUntilChanged(),
        tap(() => this.loading.set(true)),
        switchMap((q) => (q.length < MIN_CHARS ? of([] as Hit[]) : this.find(q))),
        takeUntilDestroyed(),
      )
      .subscribe((hits) => {
        this.hits.set(hits);
        this.active.set(0);
        this.loading.set(false);
      });
  }

  private find(q: string) {
    if (this.inFinance()) return this.findInBooks(q);
    if (this.ctx.isSuperAdmin()) return of(this.adminPages(q));
    return this.gis.search(q, 0, LIMIT).pipe(
      map((r) => r.items.map((i) => this.toHit(i))),
      catchError(() => of([] as Hit[])),
    );
  }

  /** In Finance, the top bar finds vouchers (number, purpose, reference) and accounts (name, code). */
  private findInBooks(q: string) {
    return forkJoin({
      vouchers: this.fin.findVouchers(q, 4).pipe(catchError(() => of([]))),
      heads: this.fin.findHeads(q, {}, 4).pipe(catchError(() => of([]))),
    }).pipe(
      map(({ vouchers, heads }): Hit[] => [
        ...vouchers.map((v): Hit => ({
          kind: 'voucher', label: v.voucherNo || `Draft ${v.draftNo}`, sub: v.narration, icon: 'ri-file-list-3-line', kindText: 'Voucher',
          go: () => this.router.navigate(['/modules/fin', 'vouchers'], { queryParams: { id: v.id } }),
        })),
        ...heads.map((h): Hit => ({
          kind: 'account', label: h.name, sub: h.code, icon: 'ri-book-open-line', kindText: 'Account',
          go: () => this.router.navigate(['/modules/fin', 'ledger'], { queryParams: { headId: h.id } }),
        })),
      ]),
    );
  }

  private toHit(i: { kind: 'ward' | 'property' | 'connection'; ref: string; label: string; subLabel: string }): Hit {
    const citizen = this.ctx.isCitizen();
    if (i.kind === 'property') {
      return {
        kind: 'property', label: i.label, sub: i.subLabel, icon: 'ri-home-4-line', kindText: 'Property',
        go: () => (citizen
          ? this.router.navigate(['/modules/ptx', 'home'], { queryParams: { upin: i.ref } })
          : this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin: i.ref } })),
      };
    }
    if (i.kind === 'connection') {
      return {
        kind: 'connection', label: i.label, sub: i.subLabel, icon: 'ri-drop-line', kindText: 'Water connection',
        go: () => this.router.navigate(['/modules/wtr', 'connections'], { queryParams: { consumerNo: i.ref } }),
      };
    }
    return {
      kind: 'ward', label: i.label, sub: 'Opens on the City Map', icon: 'ri-map-2-line', kindText: 'Ward',
      go: () => this.router.navigate(['/gis'], { queryParams: { focus: `ward:${i.ref}` } }),
    };
  }

  private adminPages(q: string): Hit[] {
    const text = q.toLowerCase();
    const hits: Hit[] = [];
    for (const sec of SUPER_ADMIN_SECTIONS) {
      for (const item of sec.items) {
        if (![item.title, item.description, item.code].some((v) => (v || '').toLowerCase().includes(text))) continue;
        hits.push({
          kind: 'page', label: item.title, sub: item.description, icon: item.icon || 'ri-file-list-3-line', kindText: 'Page',
          go: () => this.router.navigate(['/admin'], { queryParams: { section: sec.id, item: item.id } }),
        });
      }
    }
    return hits.slice(0, LIMIT);
  }

  onInput(value: string): void {
    this.query.set(value);
    this.focused.set(true);
    this.terms$.next(value);
  }

  onKey(e: KeyboardEvent): void {
    const n = this.hits().length;
    if (e.key === 'ArrowDown' && n) {
      e.preventDefault();
      this.active.set((this.active() + 1) % n);
    } else if (e.key === 'ArrowUp' && n) {
      e.preventDefault();
      this.active.set((this.active() - 1 + n) % n);
    } else if (e.key === 'Enter' && this.showList() && n) {
      e.preventDefault();
      this.choose(this.hits()[this.active()]);
    } else if (e.key === 'Escape') {
      if (this.query()) this.reset();
      else this.close();
    }
  }

  choose(h: Hit): void {
    h.go();
    this.reset();
    this.close();
    this.field?.nativeElement.blur();
  }

  toggle(): void {
    if (this.open()) {
      this.close();
      return;
    }
    this.open.set(true);
    setTimeout(() => this.field?.nativeElement.focus(), 0);
  }

  private reset(): void {
    this.query.set('');
    this.hits.set([]);
    this.terms$.next('');
  }

  private close(): void {
    this.open.set(false);
    this.focused.set(false);
  }

  @HostListener('document:click', ['$event'])
  clickOut(event: MouseEvent): void {
    if (!(this.host.nativeElement as HTMLElement).contains(event.target as Node)) this.close();
  }
}
