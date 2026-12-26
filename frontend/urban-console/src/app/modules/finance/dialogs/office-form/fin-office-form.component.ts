import { Component, WritableSignal, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinWard } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinOffice } from '../../offices/fin-offices';

interface Choice { id: string; label: string; takenBy: string; }

/** Adds or changes an office: its name, the wards it serves and the cash and bank accounts it keeps. */
@Component({
  selector: 'app-fin-office-form',
  standalone: true,
  imports: [SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="office()?.name || (first() ? 'Add the head office' : 'Add an office')" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-office" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (office(); as o) { <p>Code <span class="pj-mono">{{ o.code }}</span></p> }
        @else { <pj-field label="Short code" hint="Letters and numbers, like ZONE-1"><input class="pj-input short" maxlength="20" [value]="code()" (input)="code.set($any($event.target).value)" autocomplete="off" /></pj-field> }
        <pj-field label="Name"><input class="pj-input" maxlength="120" [value]="name()" (input)="name.set($any($event.target).value)" autocomplete="off" /></pj-field>
        @if (head()) {
          <p class="fin-note">Head office has every ward and account that no other office has, so there is nothing to choose for it.</p>
        } @else {
          <fieldset class="fo-choose">
            <legend>Wards it serves</legend>
            <span class="fin-note">Money recorded for these wards goes into this office’s accounts. {{ wards().length }} chosen.</span>
            @if (wardChoices().length > 12) { <input class="pj-input" type="search" placeholder="Find a ward" aria-label="Find a ward" [value]="find()" (input)="find.set($any($event.target).value)" /> }
            <ul>
              @for (w of shownWards(); track w.id) {
                <li [class.fo-taken]="w.takenBy"><label class="pj-choice"><input type="checkbox" [disabled]="!!w.takenBy" [checked]="wards().includes(w.id)" (change)="toggle(wards, w.id)" />
                  <span>{{ w.label }}@if (w.takenBy) { <span class="fin-note">With {{ w.takenBy }}</span> }</span></label></li>
              } @empty { <li class="fin-note">No ward matches.</li> }
            </ul>
          </fieldset>
          <fieldset class="fo-choose">
            <legend>Cash and bank accounts it keeps</legend>
            <span class="fin-note">Leave these empty if head office does all the banking.</span>
            <ul>
              @for (a of accountChoices(); track a.id) {
                <li [class.fo-taken]="a.takenBy"><label class="pj-choice"><input type="checkbox" [disabled]="!!a.takenBy" [checked]="accounts().includes(a.id)" (change)="toggle(accounts, a.id)" />
                  <span>{{ a.label }}@if (a.takenBy) { <span class="fin-note">With {{ a.takenBy }}</span> }</span></label></li>
              } @empty { <li class="fin-note">No cash or bank account yet.</li> }
            </ul>
          </fieldset>
          @if (office()) { <label class="pj-choice"><input type="checkbox" [checked]="active()" (change)="active.set($any($event.target).checked)" /><span>In use</span></label> }
        }
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-office" class="pj-btn pj-btn-main" [disabled]="busy()">{{ office() ? 'Save the changes' : 'Add the office' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinOfficeFormComponent {
  readonly open = input(false);
  readonly office = input<FinOffice | null>(null);
  readonly closed = output<void>();
  readonly saved = output<FinOffice>();

  private fin = inject(FinService);
  private readonly all = signal<FinOffice[]>([]);
  private readonly cityWards = signal<FinWard[]>([]);
  private readonly money = signal<{ id: string; code: string; name: string }[]>([]);
  readonly code = signal('');
  readonly name = signal('');
  readonly active = signal(true);
  readonly wards = signal<string[]>([]);
  readonly accounts = signal<string[]>([]);
  readonly find = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');
  /** The first office a city adds is its head office. */
  readonly first = computed(() => !this.office() && !this.all().length);
  readonly head = computed(() => this.office()?.isHead ?? this.first());

  private takenBy(kind: 'wards' | 'accounts', id: string): string {
    return this.all().find((o) => o.id !== this.office()?.id && o[kind].some((x) => x.id === id))?.name ?? '';
  }

  readonly wardChoices = computed<Choice[]>(() => this.cityWards().map((w) => ({ id: w.id, label: `${w.number} · ${w.name}`, takenBy: this.takenBy('wards', w.id) })));
  readonly accountChoices = computed<Choice[]>(() => this.money().map((a) => ({ id: a.id, label: `${a.name} (${a.code})`, takenBy: this.takenBy('accounts', a.id) })));
  readonly shownWards = computed(() => {
    const word = this.find().trim().toLowerCase();
    return this.wardChoices().filter((w) => w.label.toLowerCase().includes(word));
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const office = this.office();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.find.set('');
        this.code.set(office?.code ?? '');
        this.name.set(office?.name ?? '');
        this.active.set(office?.isActive ?? true);
        this.wards.set(office?.wards.map((w) => w.id) ?? []);
        this.accounts.set(office?.accounts.map((a) => a.id) ?? []);
        const fail = (e: unknown) => this.problem.set(errorText(e));
        this.fin.get<{ items: FinOffice[] }>('/offices', { limit: 100 }).subscribe({ next: (p) => this.all.set(p.items), error: fail });
        this.fin.wards().subscribe({ next: (w) => this.cityWards.set(w), error: fail });
        this.fin.get<{ items: any[] }>('/books/cash-accounts', { limit: 100 }).subscribe({ next: (p) => this.money.set(p.items), error: fail });
      });
    });
  }

  toggle(list: WritableSignal<string[]>, id: string): void {
    list.update((l) => (l.includes(id) ? l.filter((x) => x !== id) : [...l, id]));
  }

  save(): void {
    const office = this.office(), name = this.name().trim(), code = (office?.code ?? this.code()).trim();
    if (name.length < 3 || !code) {
      this.problem.set('Give a code and a name of at least 3 characters.');
      return;
    }
    const body = { code, name, isActive: this.active(), wardIds: this.head() ? [] : this.wards(), accountHeadIds: this.head() ? [] : this.accounts() };
    this.busy.set(true);
    this.problem.set('');
    (office ? this.fin.put<FinOffice>(`/offices/${office.id}`, body) : this.fin.post<FinOffice>('/offices', body)).subscribe({
      next: (o) => {
        this.busy.set(false);
        this.saved.emit(o);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
