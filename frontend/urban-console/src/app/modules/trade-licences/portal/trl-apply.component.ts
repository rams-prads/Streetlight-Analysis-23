import { Component, OnDestroy, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TrlAccess, TrlApplication, TrlKind, TrlPaid, TrlPlace, TrlPortalSetup, TrlPortalTrade, TrlQuote, TrlSite, TrlSpotGiven } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText } from '../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PaginationComponent, PjPage, PjRegister, TagComponent } from '../../../shared/ui';
import { TrlSpotComponent, spotProblem } from '../shared/trl-spot.component';
import { TrlSumComponent } from '../shared/trl-sum.component';
import { TrlTotalComponent, rupees } from '../shared/trl-total.component';
import { cleanGstin, errorText, gstinProblem, inSentence, letsText, quantityText, rateText } from '../trl-utils';
import { TrlPayBoxComponent } from './trl-pay-box.component';

interface Doc { name: string; ref: string; fileName: string; code: string }

const UDYAM = /^UDYAM-[A-Z]{2}-\d{2}-\d{7}$/i;

const KINDS: { kind: TrlKind; title: string; text: string }[] = [
  { kind: 'NEW', title: 'A licence for my shop or business', text: 'A shop, an office, a restaurant, a workshop, a hostel or an industry' },
  { kind: 'PART_AREA', title: 'A licence for part of a building', text: 'An ATM, a kiosk or a telecom tower in someone else\'s building' },
  { kind: 'TEMPORARY', title: 'A licence for a few days', text: 'A stall at a festival, a fair or an exhibition' },
];

/**
 * Apply for a licence (TRL-T01 to T04, T21), in four steps: the place (from Property Tax, so the trader does not type the
 * owner or the built area), the trade and its size, a check of the fee with the statements to confirm, and payment. A
 * general trade's licence is issued the moment it is paid; any other goes to the licensing section first.
 */
@Component({
  selector: 'app-trl-apply',
  standalone: true,
  imports: [NgTemplateOutlet, FormsModule, ConfirmationComponent, FieldComponent, PaginationComponent, TagComponent, TrlSumComponent, TrlSpotComponent, TrlTotalComponent, TrlPayBoxComponent],
  templateUrl: './trl-apply.component.html',
})
export class TrlApplyComponent implements OnInit, OnDestroy {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly kinds = KINDS;
  readonly money = rupees;
  readonly date = dateText;

  readonly setup = signal<TrlPortalSetup | null>(null);
  readonly places = signal<TrlPlace[]>([]);
  readonly step = signal(1);
  readonly problem = signal('');
  readonly busy = signal(false);

  // step 1: what and where
  readonly kind = signal<TrlKind>('NEW');
  readonly place = signal<TrlPlace | null>(null);
  readonly tenure = signal<'OWN' | 'RENT' | null>(null);
  rentNumber = '';
  readonly found = signal<TrlPlace | null>(null);
  readonly docs = signal<Doc[]>([]);
  /** The floor or the roof the trade uses, and what a part of a building holds. */
  readonly spot = signal<TrlSpotGiven | null>(null);
  readonly floors = signal<number[]>([]);
  temp = { tradeName: '', activity: '', wardId: '', placeNote: '', from: '', to: '' };

  // step 2: the trade
  readonly trades = new PjRegister<TrlPortalTrade>((q) => this.trl.get<PjPage<TrlPortalTrade>>('/portal/trades', q), {});
  readonly trade = signal<TrlPortalTrade | null>(null);
  form = { tradeName: '', area: null as number | null, width: null as number | null, units: null as number | null, msme: false, udyam: '', gstin: '', constitution: '', pan: '', enterprise: '', scale: '', startup: '' };
  regs: Record<string, { number: string; validTo: string }> = {};

  // the fee, as the form fills in
  readonly quote = signal<TrlQuote | null>(null);
  readonly quoteProblem = signal('');
  private quoteTimer?: ReturnType<typeof setTimeout>;
  private quoteRequest = 0;

  // step 3: confirm
  declared: boolean[] = [];
  note = '';
  mobile = '';
  readonly sent = signal<{ application: TrlApplication; message: string } | null>(null);
  readonly paid = signal<TrlPaid | null>(null);

  readonly temporary = computed(() => this.kind() === 'TEMPORARY');
  readonly steps = computed(() => {
    if (this.temporary()) return ['Your stall', 'Check and send'];
    const q = this.quote();
    return ['Your place', 'Your trade', 'Check and confirm', ...(q && !q.instant ? [] : ['Pay'])];
  });
  /** The statements to confirm, with the trade named in them. */
  statements(): string[] {
    const words = inSentence(this.temporary() ? this.temp.activity || 'the stall' : this.trade()?.name || 'the trade');
    return (this.setup()?.declarations ?? []).map((d) => d.replace('{trade}', words));
  }
  readonly sumLine = computed(() => {
    const q = this.quote();
    if (!q) return this.temporary() ? 'Give the dates to see the fee' : !this.trade() ? 'Pick a trade to see the fee' : this.trade()!.basis === 'PER_UNIT' ? 'Give the number to see the fee' : 'Give the area to see the fee';
    const w = q.working;
    return `${quantityText(w, this.trade()?.unit)} × ${rateText(w.rate, w.basis, this.trade()?.unit)}${w.raisedToMinimum ? `, raised to the smallest fee, ${this.money(w.fee)}` : ''}`;
  });

  ngOnInit(): void {
    this.trl.get<TrlPortalSetup>('/portal/setup').subscribe({
      next: (s) => {
        this.setup.set(s);
        this.declared = s.declarations.map(() => false);
      },
      error: (e) => this.problem.set(errorText(e)),
    });
    this.trl.get<PjPage<TrlPlace>>('/portal/properties', { limit: 20 }).subscribe({ next: (p) => this.places.set(p.items) });
    this.trades.limit.set(10);
    this.trades.load();
  }

  ngOnDestroy(): void {
    if (this.quoteTimer) clearTimeout(this.quoteTimer);
  }

  // ---- step 1 ----

  setKind(k: TrlKind): void {
    this.kind.set(k);
    this.spot.set(null);
    this.quote.set(null);
    this.problem.set('');
    if (k === 'TEMPORARY') this.requote();
  }

  /** The road in front and the land use at the property chosen, from the city's layers. */
  readonly site = signal<TrlSite | null>(null);

  private lookUpSite(p: TrlPlace): void {
    this.site.set(p.site ?? null);
    const use = (s: TrlSite | null) => {
      const width = s?.road?.widthFt;
      if (width && !this.form.width) {
        this.form.width = width;
        this.requote();
      }
    };
    if (p.site !== undefined) return use(p.site);
    this.trl.get<TrlPlace>('/portal/property', { number: p.upin }).subscribe({
      next: (found) => {
        if (this.place()?.id !== p.id) return;
        this.site.set(found.site ?? null);
        this.floors.set(found.floorNos ?? []);
        use(found.site ?? null);
      },
    });
  }

  choose(p: TrlPlace): void {
    if (this.place()?.id !== p.id) this.spot.set(null);
    this.floors.set(p.floorNos ?? []);
    this.lookUpSite(p);
    this.place.set(p);
    this.tenure.set(p.yours ? 'OWN' : 'RENT');
    if (p.mobile && !this.mobile) this.mobile = p.mobile;
    this.problem.set('');
  }

  find(): void {
    const no = this.rentNumber.trim();
    if (no.length < 3) {
      this.problem.set('Type the property number from the property tax bill.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.trl.get<TrlPlace>('/portal/property', { number: no }).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.found.set(p);
        this.choose(p);
      },
      error: (e) => {
        this.busy.set(false);
        this.found.set(null);
        this.problem.set(errorText(e));
      },
    });
  }

  /** The files attached for one paper the city asks for. */
  docsFor(code: string): Doc[] {
    return this.docs().filter((d) => d.code === code);
  }

  attach(event: Event, name: string, code: string): void {
    const files = Array.from((event.target as HTMLInputElement).files ?? []);
    for (const file of files) {
      this.busy.set(true);
      this.trl.upload(file).subscribe({
        next: (r) => {
          this.busy.set(false);
          this.docs.update((d) => [...d, { name, code, ref: r.ref, fileName: r.fileName }]);
        },
        error: (e) => {
          this.busy.set(false);
          this.problem.set(errorText(e));
        },
      });
    }
    (event.target as HTMLInputElement).value = '';
  }

  removeDoc(ref: string): void {
    this.docs.update((d) => d.filter((x) => x.ref !== ref));
  }

  // ---- step 2 ----

  pick(t: TrlPortalTrade): void {
    this.trade.set(t);
    this.requote();
  }

  /** Works the fee out again shortly after the person stops typing. */
  requote(): void {
    if (this.quoteTimer) clearTimeout(this.quoteTimer);
    this.quoteTimer = setTimeout(() => this.runQuote(), 300);
  }

  private runQuote(): void {
    const t = this.trade();
    const f = this.form;
    this.quoteProblem.set('');
    let query: Record<string, unknown>;
    if (this.temporary()) {
      if (!this.temp.from || !this.temp.to) return this.quote.set(null);
      query = { kind: 'TEMPORARY', tempFrom: this.temp.from, tempTo: this.temp.to };
    } else {
      if (!t) return this.quote.set(null);
      const area = t.basis !== 'PER_UNIT' ? f.area : 0;
      if ((t.basis !== 'PER_UNIT' && !area) || (t.basis === 'AREA_ROAD' && !f.width) || (t.basis === 'PER_UNIT' && !f.units)) return this.quote.set(null);
      query = { kind: this.kind(), categoryId: t.id, area, width: t.basis === 'AREA_ROAD' ? f.width : 0, units: t.basis === 'PER_UNIT' ? f.units : 0, msme: f.msme,
        propertyNumber: this.place()?.upin, tenure: this.tenure(), constitution: f.constitution || undefined,
        spot: this.spot()?.kind, enterprise: f.enterprise || undefined, scale: this.asks('scale') ? f.scale || undefined : undefined, proved: this.proved() || undefined };
    }
    const id = ++this.quoteRequest;
    this.trl.get<TrlQuote>('/portal/quote', query).subscribe({
      next: (q) => {
        if (id !== this.quoteRequest) return;
        this.quote.set(q);
        for (const n of q.needs) this.regs[n.kind] ??= { number: '', validTo: '' };
      },
      error: (e) => {
        if (id !== this.quoteRequest) return;
        this.quote.set(null);
        this.quoteProblem.set(errorText(e));
      },
    });
  }

  // ---- industries, small enterprises, startups and home businesses ----

  /** Whether the kind of enterprise chosen is asked for its size, its Udyam number or its startup number. */
  asks(what: 'scale' | 'udyam' | 'startup'): boolean {
    const kind = this.setup()?.enterprise.kinds.find((k) => k.code === this.form.enterprise);
    return !!kind?.asks.includes(what) && !(what === 'udyam' && this.form.scale === 'LARGE');
  }

  /** The number that earns the enterprise what the city lets it off is given, in the right form. */
  proved(): boolean {
    if (this.asks('startup')) return new RegExp(this.setup()!.enterprise.startupPattern).test(this.form.startup.trim().toUpperCase());
    return this.asks('udyam') && UDYAM.test(this.form.udyam.trim());
  }

  readonly lets = computed(() => {
    const q = this.quote();
    return q ? letsText(q.lets, q.instant && !this.trade()?.isGeneral, q.working.concessionPercent) : '';
  });

  // ---- moving between steps ----

  next(): void {
    this.problem.set('');
    const s = this.step();
    if (this.temporary()) {
      if (s === 1) {
        const t = this.temp;
        if (t.tradeName.trim().length < 3 || !t.activity.trim() || !t.wardId || !t.placeNote.trim() || !t.from || !t.to) {
          return this.problem.set('Give the stall a name, say what it sells, and give the ward, the place and the dates.');
        }
        if (!this.quote()) return this.problem.set(this.quoteProblem() || 'The dates do not give a fee yet. Check them.');
        this.step.set(2);
      }
      return;
    }
    if (s === 1) {
      if (!this.place()) return this.problem.set('Choose the property the trade is in.');
      const place = spotProblem(this.spot(), this.kind() === 'PART_AREA');
      if (place) return this.problem.set(place);
      this.step.set(2);
    } else if (s === 2) {
      const t = this.trade();
      if (!t) return this.problem.set('Choose a trade from the list.');
      if (this.form.tradeName.trim().length < 3) return this.problem.set('Give the name on the signboard.');
      if (!this.quote()) return this.problem.set(this.quoteProblem() || 'Give the size of the place to see the fee.');
      if (this.asks('scale') && !this.form.scale) return this.problem.set('Say whether the enterprise is micro, small, medium or large.');
      if (this.asks('udyam') && this.form.udyam.trim() && !UDYAM.test(this.form.udyam.trim())) return this.problem.set('An Udyam number looks like UDYAM-TS-09-0031872.');
      if (this.asks('startup') && this.form.startup.trim() && !this.proved()) return this.problem.set(this.setup()!.enterprise.startupHint);
      if (!this.form.enterprise && this.form.msme && !/^UDYAM-[A-Z]{2}-\d{2}-\d{7}$/i.test(this.form.udyam.trim())) return this.problem.set('An Udyam number looks like UDYAM-TS-09-0031872.');
      const gst = cleanGstin(this.form.gstin);
      if (gst && gstinProblem(gst)) return this.problem.set(gstinProblem(gst));
      const q = this.quote()!;
      if (q.blocks.length) return this.problem.set(q.blocks.join(' '));
      if (!this.form.constitution) return this.problem.set('Choose what kind of business holds the licence.');
      const pan = this.form.pan.replace(/\s+/g, '').toUpperCase();
      if (pan && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(pan)) return this.problem.set('A PAN has 10 characters: five letters, four digits and a letter, such as ABCPK1234F.');
      for (const n of q.needs) {
        const given = this.regs[n.kind]?.number.trim();
        if (given && n.pattern && !new RegExp(n.pattern).test(given)) return this.problem.set(n.patternHint || `The ${n.name.toLowerCase()} number is not in the right form.`);
      }
      const absent = q.documents.filter((d) => !this.docsFor(d.code).length).map((d) => d.name);
      if (absent.length) return this.problem.set(`Attach ${absent.length > 1 ? absent.slice(0, -1).join(', ') + ' and ' + absent[absent.length - 1] : absent[0]}.`);
      const missing = this.quote()!.needs.filter((n) => !this.regs[n.kind]?.number.trim());
      if (missing.length && this.quote()!.instant) return this.problem.set(`Give the ${missing.map((n) => n.name).join(' and the ')} number: the licence is issued at once, so it is needed now.`);
      this.step.set(3);
    }
  }

  back(): void {
    this.problem.set('');
    this.step.update((s) => Math.max(1, s - 1));
  }

  /** Sends the application: a general trade goes on to pay, any other to the licensing section. */
  send(): void {
    this.problem.set('');
    if (this.declared.some((d) => !d)) return this.problem.set('Confirm each statement to send the application.');
    if (this.temporary()) {
      const absent = (this.quote()?.documents ?? []).filter((d) => !this.docsFor(d.code).length).map((d) => d.name);
      if (absent.length) return this.problem.set(`Attach ${absent.join(' and ')}.`);
    }
    if (!/^[6-9]\d{9}$/.test(this.mobile.replace(/\D/g, ''))) return this.problem.set('Give a 10-digit mobile number for messages about the licence.');
    const t = this.trade();
    const body = this.temporary()
      ? { kind: 'TEMPORARY', tradeName: this.temp.tradeName.trim(), activity: this.temp.activity.trim(), wardId: this.temp.wardId,
          placeNote: this.temp.placeNote.trim(), tempFrom: this.temp.from, tempTo: this.temp.to }
      : { kind: this.kind(), categoryId: t!.id, tradeName: this.form.tradeName.trim(), propertyNumber: this.place()!.upin, tenure: this.tenure(),
          areaSqft: t!.basis !== 'PER_UNIT' ? Number(this.form.area) : 0, roadWidthFt: t!.basis === 'AREA_ROAD' ? Number(this.form.width) : 0,
          units: t!.basis === 'PER_UNIT' ? Number(this.form.units) : 0, isMsme: !this.form.enterprise && this.form.msme,
          udyamNo: (this.form.enterprise ? this.asks('udyam') : this.form.msme) ? this.form.udyam.trim().toUpperCase() || null : null, spot: this.spot(),
          enterprise: this.form.enterprise ? { kind: this.form.enterprise, scale: this.asks('scale') ? this.form.scale : null, startupNo: this.asks('startup') ? this.form.startup.trim().toUpperCase() || null : null } : null,
          gstin: cleanGstin(this.form.gstin) || null,
          constitution: this.form.constitution, pan: this.form.pan.replace(/\s+/g, '').toUpperCase() || null,
          registrations: Object.entries(this.regs).filter(([, r]) => r.number.trim()).map(([kind, r]) => ({ kind, number: r.number.trim(), validTo: r.validTo || null })) };
    this.busy.set(true);
    this.trl.post<{ application: TrlApplication; message: string }>('/portal/applications', {
      ...body, mobile: this.mobile.replace(/\D/g, ''), declarations: this.statements(), note: this.note.trim() || null,
      documents: this.docs().map((d) => ({ name: d.name, ref: d.ref, code: d.code })),
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.sent.set(r);
        if (r.application.status === 'PAYMENT_DUE') this.step.set(4);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  again(): void {
    this.sent.set(null);
    this.paid.set(null);
    this.step.set(1);
    this.trade.set(null);
    this.quote.set(null);
    this.place.set(null);
    this.found.set(null);
    this.spot.set(null);
    this.docs.set([]);
    this.form = { tradeName: '', area: null, width: null, units: null, msme: false, udyam: '', gstin: '', constitution: '', pan: '', enterprise: '', scale: '', startup: '' };
    this.temp = { tradeName: '', activity: '', wardId: '', placeNote: '', from: '', to: '' };
    this.regs = {};
    this.note = '';
    this.declared = (this.setup()?.declarations ?? []).map(() => false);
  }

  /** "your trade", as the next button names the next step. */
  lower(text: string): string {
    return text ? text.charAt(0).toLowerCase() + text.slice(1) : '';
  }

  regName(kind: string): string {
    return this.setup()?.registrationKinds.find((k) => k.code === kind)?.name ?? kind;
  }

  regExample(kind: string): string {
    return this.setup()?.registrationKinds.find((k) => k.code === kind)?.example ?? '';
  }

  /** Days between the dates the stall trades, both included. */
  readonly tempDays = computed(() => this.quote()?.working.basis === 'TEMPORARY' ? this.quote()!.working.quantity : 0);
}
