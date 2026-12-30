import { Component, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvItem, InvOptions } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { newKey } from '../../water/water-utils';
import { InvPickComponent } from '../parts/inv-pick.component';
import { can, dayFrom, num, qty, rupees, unitWord } from '../inv-utils';

interface Line { x: InvItem; quantity: number | null }

/** Asking for material (SRS INV-FR-004): what, how much, for which job and by when. */
@Component({
  selector: 'app-inv-ask',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent, InvPickComponent, PageHeaderComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('requests')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All requests</button>
    <pj-page-header title="Ask for material" hint="Your officer approves it, and the nearest store that has it keeps it aside for you." />
    <form class="inv-ask" (submit)="$event.preventDefault(); send()" novalidate>
      <section class="uch-card" aria-labelledby="ia-what"><h2 id="ia-what">What you need</h2>
        <app-inv-pick label="Find an item to add" [without]="codes()" (picked)="add($event)" />
        <ul class="inv-basket">@for (l of lines(); track l.x.code; let i = $index) {
          <li><div class="inv-basket-name"><b>{{ l.x.name }}</b><small [class.uch-bad]="l.x.free <= 0 || over(l)">{{ stock(l) }}</small>@if (l.x.hazardous) { <small class="inv-care"><app-icon name="ri-alert-line" [size]="14"></app-icon> {{ l.x.careNote || 'Handle with care' }}</small> }</div>
            <label class="inv-basket-n"><span class="pj-sr-only">How much {{ l.x.name }}, in {{ l.x.unit }}</span><input class="pj-input" type="number" inputmode="decimal" min="0.001" step="any" [name]="'q' + l.x.code" [ngModel]="l.quantity" (ngModelChange)="set(i, $event)" [attr.aria-invalid]="tried() && !(l.quantity! > 0)" /><span>{{ unitWord(l.x.unit, l.quantity) }}</span></label>
            <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Take off ' + l.x.name" (click)="off(i)">Remove</button></li>
        } @empty { <li class="uch-none">Nothing chosen yet. Search for an item above.</li> }</ul>
        @if (tried() && linesError()) { <p class="uch-bad" role="alert">{{ linesError() }}</p> }
        @if (cost() && seesCost()) { <p class="inv-total"><span>About</span> <b>{{ rupees(cost()) }}</b></p> }
      </section>
      <section class="uch-card" aria-labelledby="ia-job"><h2 id="ia-job">What it is for</h2>
        <div class="uch-form">
          <pj-field label="Department" [error]="err('department')"><select class="pj-input" name="department" [(ngModel)]="f.department"><option value="">Choose</option>@for (d of departments(); track d.code) { <option [value]="d.code">{{ d.name }}</option> }</select></pj-field>
          <pj-field label="Kind of work"><select class="pj-input" name="jobType" [(ngModel)]="f.jobType">@for (t of o().jobTypes; track t.value) { <option [value]="t.value">{{ t.text }}</option> }</select></pj-field>
          <pj-field label="Job" hint="A few words that say what it is" [error]="err('jobTitle')"><input class="pj-input" name="jobTitle" maxlength="250" [(ngModel)]="f.jobTitle" /></pj-field>
          <pj-field [label]="f.jobType === 'WATER_COMPLAINT' ? 'Complaint number' : 'Job number'" [optional]="f.jobType !== 'WATER_COMPLAINT'" [error]="err('jobRef')"><input class="pj-input" name="jobRef" maxlength="60" [(ngModel)]="f.jobRef" /></pj-field>
          <pj-field label="Ward" [optional]="true" hint="Helps to choose the nearest store"><select class="pj-input" name="wardId" [(ngModel)]="f.wardId"><option value="">Choose</option>@for (w of o().wards; track w.id) { <option [value]="w.id">Ward {{ w.number }}, {{ w.name }}</option> }</select></pj-field>
          <pj-field label="Needed by" [error]="err('neededBy')"><input class="pj-input" type="date" name="neededBy" [min]="today" [(ngModel)]="f.neededBy" /></pj-field>
        </div>
        <label class="inv-tick"><input type="checkbox" name="urgent" [(ngModel)]="f.urgent" /> <span>Urgent: work has stopped without it</span></label>
        <pj-field label="Note" [optional]="true"><textarea class="pj-input" rows="2" name="note" maxlength="500" [(ngModel)]="f.note"></textarea></pj-field>
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Send the request</button><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('requests')">Cancel</button></div>
      </section>
    </form>
  `,
})
export class InvAskComponent {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  private pick = viewChild.required(InvPickComponent);
  readonly lines = signal<Line[]>([]);
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly today = dayFrom(0);
  readonly num = num;
  readonly rupees = rupees;
  readonly unitWord = unitWord;
  readonly codes = computed(() => this.lines().map((l) => l.x.code));
  readonly cost = computed(() => this.lines().reduce((s, l) => s + (num(l.quantity) || 0) * l.x.rate, 0));
  readonly seesCost = computed(() => can(this.o(), 'value.view'));
  /** A person asks for their own department; the stores ask for anyone. */
  readonly departments = computed(() => { const own = this.o().departments.filter((d) => d.mine); return own.length ? own : this.o().departments; });
  private key = newKey();
  f = { department: '', jobType: 'WORK', jobTitle: '', jobRef: '', wardId: '', neededBy: dayFrom(1), urgent: false, note: '' };

  constructor() {
    queueMicrotask(() => { if (this.departments().length === 1) this.f.department = this.departments()[0].code; });
  }

  add(x: InvItem): void {
    this.lines.update((all) => [...all, { x, quantity: null }]);
    setTimeout(() => (document.querySelector('.inv-basket li:last-child input') as HTMLElement | null)?.focus());
  }

  set(i: number, v: number | null): void {
    this.lines.update((all) => all.map((l, k) => (k === i ? { ...l, quantity: v } : l)));
  }

  off(i: number): void {
    this.lines.update((all) => all.filter((_, k) => k !== i));
    this.pick().focus();
  }

  over(l: Line): boolean {
    return (num(l.quantity) || 0) > l.x.free;
  }

  stock(l: Line): string {
    if (l.x.free <= 0) return 'None left in any store: it will have to be bought';
    return this.over(l) ? `Only ${qty(l.x.free, l.x.unit)} left: the rest will have to be bought` : `${qty(l.x.free, l.x.unit)} free to give`;
  }

  linesError(): string {
    return !this.lines().length ? 'Add at least one item' : this.lines().some((l) => !(num(l.quantity)! > 0)) ? 'Enter how much of each item you need' : '';
  }

  err(k: string): string {
    if (!this.tried()) return '';
    if (k === 'department') return this.f.department ? '' : 'Choose the department';
    if (k === 'jobTitle') return this.f.jobTitle.trim().length >= 3 ? '' : 'Say what the job is';
    if (k === 'jobRef') return this.f.jobType === 'WATER_COMPLAINT' && !this.f.jobRef.trim() ? 'Enter the complaint number' : '';
    return !this.f.neededBy ? 'Choose a day' : this.f.neededBy < this.today ? 'Choose today or a later day' : '';
  }

  send(): void {
    this.tried.set(true);
    if (this.busy() || this.linesError() || ['department', 'jobTitle', 'jobRef', 'neededBy'].some((k) => this.err(k))) return;
    this.busy.set(true);
    this.problem.set('');
    const f = this.f;
    this.api.post<{ requestNo: string }>('/requests', { ...f, jobTitle: f.jobTitle.trim(), jobRef: f.jobRef.trim().toUpperCase() || null, wardId: f.wardId || null, note: f.note.trim() || null, clientKey: this.key, lines: this.lines().map((l) => ({ item: l.x.code, quantity: l.quantity })) }).subscribe({
      next: (r) => { this.busy.set(false); this.navigate.emit(`requests/${r.requestNo}`); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }
}
