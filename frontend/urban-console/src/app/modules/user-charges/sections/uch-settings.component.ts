import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { tap } from 'rxjs';
import { UchOptions, UchPage } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { dateText } from '../../../shared/format/pj-format';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { UchValueComponent } from '../parts/uch-value.component';
import { CYCLE_TEXT, GROUP_TEXT, MODE_TEXT, can, dayFrom } from '../uch-utils';

interface Setting { key: string; name: string; about: string; value: any; isDefault: boolean; versions: { value: any; effectiveFrom: string; reason: string; createdBy: string; createdAt: string }[] }

/** How often an account is billed. A market day is charged on the day, so it is not one of them. */
const BILL_CYCLES = Object.fromEntries(Object.entries(CYCLE_TEXT).filter(([code]) => code !== 'DAILY'));

/** Settings: everything the council decides, each change kept with its reason and the day it starts. The Commissioner changes them. */
@Component({
  selector: 'app-uch-settings',
  standalone: true,
  imports: [...PJ_UI, FormsModule, UchValueComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @let r = list;
    <div class="uch-split">
      <section class="uch-block" aria-label="Settings">
        <pj-filter-bar searchLabel="Search settings" [placeholder]="placeholder()" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
        @if (r.failed()) { <pj-error-state heading="We could not load the settings" (retry)="r.load()" /> } @else {
          <ul class="uch-pick" [attr.aria-busy]="r.loading()">@for (s of r.rows(); track s.key) { <li><button type="button" [attr.aria-pressed]="picked()?.key === s.key" (click)="pick(s)"><b>{{ s.name }}</b><span>{{ s.isDefault ? 'As it came' : 'Changed by the city' }}</span></button></li> } @empty { @if (!r.loading()) { <li><pj-empty-state icon="ri-settings-3-line" heading="No setting matches" text="Try a shorter word." /></li> } }</ul>
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="setting" many="settings" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        }
      </section>
      @if (picked(); as s) {
        <section class="uch-card uch-place" [attr.aria-label]="s.name">
          <h2>{{ s.name }}</h2><p class="ptx-muted">{{ s.about }}</p>
          <form class="uch-setting" (submit)="$event.preventDefault(); save(s)" novalidate>
            <app-uch-value [value]="draft()" [label]="simple() ? s.name : ''" [name]="s.key" [readonly]="!manage()" [codes]="codes()" (changed)="draft.set($event)" />
            @if (manage() && changed()) {
              <div class="uch-form"><pj-field label="Starts on"><input class="pj-input" type="date" name="from" [min]="today" [(ngModel)]="from" /></pj-field><pj-field label="Why it changes" [error]="error()"><input class="pj-input" name="reason" maxlength="1000" [(ngModel)]="reason" /></pj-field></div>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Save the change</button><button type="button" class="pj-btn pj-btn-secondary" (click)="pick(s)">Undo</button></div>
            } @else if (!manage()) { <p class="ptx-muted">Only the Commissioner can change this.</p> }
          </form>
          @if (s.versions.length) { <h3>Changes</h3><ul class="uch-lines">@for (v of s.versions; track v.createdAt) { <li><div><b>From {{ date(v.effectiveFrom) }}</b><small>{{ v.reason }}</small></div><span>{{ v.createdBy }}</span></li> }</ul> }
        </section>
      }
    </div>
  `,
})
export class UchSettingsComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly placeholder = input('Bills, fines, parking');
  private api = inject(UchService);
  readonly list = new PjRegister<Setting>((q) => this.api.get<UchPage<Setting>>('/settings', q).pipe(tap((p) => { if (!this.picked() && p.items.length) this.pick(p.items.find((s) => s.key === this.saved) || p.items[0]); })), {});
  readonly picked = signal<Setting | null>(null);
  private readonly kinds = signal<Record<string, string>>({});
  readonly codes = computed(() => ({ kinds: this.kinds(), cycles: BILL_CYCLES, modes: MODE_TEXT, groups: GROUP_TEXT, departments: this.nocs() }));
  private readonly nocs = computed(() => this.list.rows().find((s) => s.value?.nocs && !Array.isArray(s.value.nocs))?.value.nocs || {});
  readonly draft = signal<any>(null);
  readonly done = signal('');
  readonly problem = signal('');
  readonly error = signal('');
  readonly busy = signal(false);
  readonly today = dayFrom(0);
  readonly date = dateText;
  private saved = '';
  from = this.today;
  reason = '';
  readonly manage = computed(() => can(this.o(), 'settings.manage'));
  readonly simple = computed(() => typeof this.draft() !== 'object' || Array.isArray(this.draft()));
  readonly changed = computed(() => JSON.stringify(this.draft()) !== JSON.stringify(this.picked()?.value));

  ngOnInit(): void {
    this.list.limit.set(20);
    // Town Planning shows its own settings here and has no billing categories
    if (can(this.o(), 'rates.view')) this.api.get<{ code: string; nameEn: string }[]>('/categories').subscribe((rows) => this.kinds.set(Object.fromEntries(rows.map((c) => [c.code, c.nameEn]))));
    this.list.load();
  }

  pick(s: Setting): void {
    this.picked.set(s);
    this.draft.set(structuredClone(s.value));
    this.reason = '';
    this.from = this.today;
    this.error.set('');
    this.problem.set('');
  }

  save(s: Setting): void {
    this.error.set(this.reason.trim().length < 5 ? 'Say why, in five letters or more' : '');
    if (this.error()) return;
    this.busy.set(true);
    this.problem.set('');
    this.api.put<{ message: string }>(`/settings/${s.key}`, { value: this.draft(), reason: this.reason.trim(), effectiveFrom: this.from }).subscribe({
      next: (r) => { this.busy.set(false); this.done.set(r.message); this.saved = s.key; this.picked.set(null); this.list.load(); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }
}
