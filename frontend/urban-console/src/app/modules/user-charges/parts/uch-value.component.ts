import { Component, computed, forwardRef, input, output } from '@angular/core';

/** Plain words for the names settings are kept under; anything not here is read from the name itself. */
const WORDS: Record<string, string> = {
  dueDays: 'Days to pay a bill', homeCycle: 'How often homes are billed', cycles: 'Ways of billing', freeDays: 'Days missed before anything is taken off', enabled: 'In use', percentPerMonth: 'Percent a month', graceDays: 'Days before it starts',
  kgPerDay: 'Kg of waste a day', areaSqft: 'Built-up area (sq ft)', registerDays: 'Days to register', checkEveryMonths: 'Months between checks', chargeProcessed: 'Charge for waste they treat themselves', percent: 'Percent', included: 'The price has the tax in it',
  name: 'Name', nameTe: 'Name in Telugu', code: 'Short code', door: 'In the field', counter: 'At the counter', parking: 'At parking places', steps: 'Steps', afterDays: 'Days after the last day to pay', answerDays: 'Days to answer', leastAmount: 'Least amount to chase (₹)', casePrefix: 'Letters before a case number',
  decideDays: 'Days to decide', kinds: 'Kinds', maxMonths: 'Longest, in months', proof: 'Proof asked for', groups: 'Who can ask', appeal: 'What people are told about appeals', payDays: 'Days to pay', repeatMonths: 'Months a repeat counts in', repeatTimes: 'Times before it is a repeat offender', amounts: 'Fine the first time, second time and after (₹)',
  leadDays: 'Days’ notice needed', unit: 'Counted by', base: 'Fixed charge (₹)', perUnit: 'For each one (₹)', monthly: 'By the month (₹)', daily: 'By the day (₹)', upkeepMonthly: 'Upkeep a month (₹)', units: 'Markets and trucks, by the month (₹)', blockRenewalOver: 'Dues that stop a renewal (₹)',
  purposes: 'What it can be booked for', payHours: 'Hours to pay', aheadDays: 'Days ahead it can be booked', policeOver: 'People above which the police must agree', refundDays: 'Days to return a deposit', cancel: 'Money back when it is cancelled', daysBefore: 'Days before', refundPercent: 'Percent returned',
  classes: 'Kinds of vehicle', commercial: 'Commercial', zones: 'Zones', roadTimes: 'Times the price for commercial vehicles on a road', graceMinutes: 'Minutes free after the time ends', peaks: 'Busy hours', days: 'Days (1 is Monday)', from: 'From', to: 'To', times: 'Times the usual price', fullTimes: 'When nearly full', overPercent: 'Percent of bays taken',
  junctionM: 'Metres to keep from a junction', residentLimit: 'Residents’ permits for each property', leaseDueDays: 'Days for a contractor to pay', overstayAfterMinutes: 'Minutes over before it is called late', fines: 'Fines', amount: 'Amount (₹)', clampCharge: 'Charge for a clamp (₹)', towCharge: 'Charge for towing (₹)', default: 'All others',
  decideDaysBefore: 'Days before the event it is decided', committeeYears: 'Longest permit for a committee, in years', largeCrowd: 'People that make a large crowd', festivals: 'Festivals', route: 'Moves along a route', perDay: 'For each day (₹)', per100m: 'For every 100 m (₹)', per100sqm: 'For every 100 sq m (₹)', per100people: 'For every 100 people (₹)',
  deposit: 'Deposit (₹)', concessionPercent: 'Percent off', nocs: 'Departments asked', yearly: 'Held every year', conditions: 'Conditions', module: 'What it carries', direction: 'Which way', propertyUse: 'By use of the property', accommodation: 'Places to stay', trade: 'By trade', tradeClass: 'By class of trade', tradeDefault: 'Any other trade', FREE: 'Free vending zone', FIRE: 'Fire department', ROAD: 'Use of a road', TWO: 'Two-wheeler', CAR: 'Car', kgPer100sqft: 'Kg of waste a day for every 100 sq ft',
};
const LIST_OF: Record<string, string> = { groups: 'groups', door: 'modes', counter: 'modes', parking: 'modes', cycles: 'cycles', homeCycle: 'cycles', nocs: 'departments' };
const codeLike = (k: string) => k === k.toUpperCase();

export function wordsFor(key: string): string {
  if (WORDS[key]) return WORDS[key];
  if (codeLike(key)) return key.length > 4 || key.includes('_') ? key[0] + key.slice(1).toLowerCase().replace(/_/g, ' ') : key;
  const w = key.replace(/([A-Z0-9]+)/g, ' $1').toLowerCase();
  return w[0].toUpperCase() + w.slice(1);
}

/** The same shape with nothing in it, for a new row of a list. */
export function blank(v: any): any {
  if (Array.isArray(v)) return [];
  if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, blank(x)]));
  return typeof v === 'number' ? 0 : typeof v === 'boolean' ? false : '';
}

/** One value of a setting, whatever its shape: a number, words, yes or no, a list or a group of these. Each change gives the whole value anew. */
@Component({
  selector: 'app-uch-value',
  standalone: true,
  imports: [forwardRef(() => UchValueComponent)],
  template: `
    @switch (shape()) {
      @case ('yes') { <label class="uch-tick"><input type="checkbox" [checked]="value()" [disabled]="readonly()" (change)="put($any($event.target).checked)" /> <span>{{ label() }}</span></label> }
      @case ('number') { <label class="uch-val"><span>{{ label() }}</span><input class="pj-input" type="number" step="any" [value]="value()" [disabled]="readonly()" (input)="number($any($event.target).value)" /></label> }
      @case ('code') { <label class="uch-val"><span>{{ label() }}</span><select class="pj-input" [value]="value()" [disabled]="readonly()" (change)="put($any($event.target).value)">@for (c of codeList(); track c[0]) { <option [value]="c[0]" [selected]="c[0] === value()">{{ c[1] }}</option> }</select></label> }
      @case ('text') { <label class="uch-val" [class.long]="('' + value()).length > 40"><span>{{ label() }}</span><input class="pj-input" [value]="value() ?? ''" [disabled]="readonly()" (input)="put($any($event.target).value)" /></label> }
      @case ('words') {
        <fieldset class="uch-vals"><legend>{{ label() }}</legend>
          @for (x of value(); track $index; let i = $index) { <span class="uch-item">@if (coded()) { <select class="pj-input" [disabled]="readonly()" [attr.aria-label]="label() + ', ' + (i + 1)" (change)="at(i, $any($event.target).value)">@for (c of codeList(); track c[0]) { <option [value]="c[0]" [selected]="c[0] === x">{{ c[1] }}</option> }</select> } @else { <input class="pj-input" [type]="numbers() ? 'number' : 'text'" [value]="x" [disabled]="readonly()" [attr.aria-label]="label() + ', ' + (i + 1)" (change)="at(i, numbers() ? +$any($event.target).value : $any($event.target).value)" /> }@if (!readonly()) { <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Remove ' + x" (click)="drop(i)">Remove</button> }</span> }
          @if (!readonly()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="add()">Add one</button> }
        </fieldset>
      }
      @case ('rows') {
        <fieldset class="uch-rows"><legend>{{ label() }}</legend>
          @for (x of value(); track $index; let i = $index) { <details class="uch-row"><summary>{{ x.name || x.code || summary(x) || 'New one' }}</summary><app-uch-value [value]="x" label="" [readonly]="readonly()" [name]="name()" [codes]="codes()" (changed)="at(i, $event)" />@if (!readonly()) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="drop(i)">Remove this one</button> }</details> }
          @if (!readonly()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="add()">Add one</button> }
        </fieldset>
      }
      @default {
        <fieldset [class]="label() ? 'uch-group' : 'uch-group plain'">@if (label()) { <legend>{{ label() }}</legend> }
          @for (k of keys(); track k) { @if (value()[k]?.module && value()[k]?.direction) {
            <label class="uch-tick"><input type="checkbox" [checked]="value()[k].enabled" [disabled]="readonly()" (change)="set(k, { ...value()[k], enabled: $any($event.target).checked })" /> <span>{{ link(value()[k].module) }}</span></label>
          } @else { <app-uch-value [value]="value()[k]" [label]="words(k)" [name]="k" [readonly]="readonly()" [codes]="codes()" (changed)="set(k, $event)" /> } }
        </fieldset>
      }
    }
  `,
})
export class UchValueComponent {
  readonly value = input.required<any>();
  readonly label = input('');
  readonly readonly = input(false);
  /** The setting or field this value is, which says what list its codes come from. */
  readonly name = input('');
  /** Lists of codes with their names (`kinds` of user, billing `cycles`, `modes` of paying, `groups`, `departments`): chosen by name, never typed. */
  readonly codes = input<Record<string, Record<string, string>>>({});
  readonly changed = output<any>();
  readonly words = wordsFor;
  /** A link with another module is one yes or no, named by what it carries. */
  readonly link = (module: string) => module.replace(/ \(Module \d+\)/, '');
  private readonly list = computed(() => this.codes()[LIST_OF[this.name()] || 'kinds'] || {});
  readonly codeList = computed(() => Object.entries(this.list()));
  readonly coded = computed(() => Array.isArray(this.value()) && !!LIST_OF[this.name()] && this.codeList().length > 0);
  readonly keys = computed(() => Object.keys(this.value() || {}));
  readonly numbers = computed(() => Array.isArray(this.value()) && this.value().length > 0 && this.value().every((x: any) => typeof x === 'number'));
  readonly shape = computed(() => {
    const v = this.value();
    if (Array.isArray(v)) return v.some((x) => x && typeof x === 'object') ? 'rows' : 'words';
    return typeof v === 'boolean' ? 'yes' : typeof v === 'number' ? 'number' : v && typeof v === 'object' ? 'group' : typeof v === 'string' && this.list()[v] ? 'code' : 'text';
  });

  put(v: any): void {
    this.changed.emit(v);
  }

  number(v: string): void {
    if (v !== '' && !Number.isNaN(Number(v))) this.changed.emit(Number(v));
  }

  set(k: string, v: any): void {
    this.changed.emit({ ...this.value(), [k]: v });
  }

  at(i: number, v: any): void {
    this.changed.emit(this.value().map((x: any, n: number) => (n === i ? v : x)));
  }

  drop(i: number): void {
    this.changed.emit(this.value().filter((_: any, n: number) => n !== i));
  }

  add(): void {
    const v = this.value();
    this.changed.emit([...v, this.coded() ? this.codeList()[0][0] : v.length ? blank(v[0]) : '']);
  }

  summary(x: any): string {
    return Object.entries(x).filter(([, v]) => typeof v !== 'object').slice(0, 2).map(([k, v]) => `${wordsFor(k)}: ${v}`).join(', ');
  }
}
