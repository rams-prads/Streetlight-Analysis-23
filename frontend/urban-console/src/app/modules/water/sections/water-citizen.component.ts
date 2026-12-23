import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { WaterAccess, WaterBill, WaterComplaint } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { BILL_TONE, BillState, billState, billStateText, greetingText, unpaidByBill } from '../../../shared/citizen/citizen-dues';
import { ItemListComponent, OweComponent, PjItem, PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import { EmptyStateComponent, PjTone } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { WaterCitizenApplyComponent } from '../dialogs/citizen-apply/water-citizen-apply.component';
import { WaterCitizenComplaintComponent } from '../dialogs/citizen-complaint/water-citizen-complaint.component';
import { WaterCitizenFindComponent } from '../dialogs/citizen-find/water-citizen-find.component';
import { WaterCitizenPayComponent } from '../dialogs/citizen-pay/water-citizen-pay.component';
import { WaterCitizenReadingComponent } from '../dialogs/citizen-reading/water-citizen-reading.component';
import { WaterCitizenSupplyComponent } from '../dialogs/water-citizen-supply.component';
import { WaterCitizenTripsComponent } from '../dialogs/trips/water-citizen-trips.component';
import { WaterKnownProblemsComponent } from '../dialogs/water-known-problems.component';
import { WaterCitizenAnswerComponent } from '../dialogs/citizen-answer/water-citizen-answer.component';
import { callName } from '../call-utils';
import { waterComplaintTag } from '../dialogs/complaint-panel/water-complaint-panel.component';
import { WaterDocumentComponent } from '../water-document.component';
import { errorText } from '../water-utils';
import { CitizenServiceAnswer } from '../../../core/models/water-service.model';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { changeAsk } from '../dialogs/service/application-asks';
import { WaterCitizenNoticesComponent, noticeAsk, specialReadingAsk } from '../dialogs/service/water-citizen-notices.component';
import { WaterCitizenDashboardComponent } from './water-citizen-dashboard.component';

const FOUND_KEY = 'urban_wtr_citizen';
const PARTS = ['connection', 'pay', 'bills', 'reading', 'complaints', 'apply', 'supply', 'vehicles'];

/** One bill with how it stands. */
interface BillLine {
  bill: any;
  unpaid: number;
  state: BillState;
}

/**
 * Citizen self-service, one part per sidebar item: find the connection (SRS 3.1.1), pay, bills and receipts, own meter
 * reading (WB-18), complaints with photo and location (WB-50) and tracking, and applying for a new connection (WB-01).
 * The home follows the layout both citizen portals share (spec 7.3). The connection found is kept while the citizen moves
 * between the parts, and for the rest of the browser tab. Login by mobile OTP is a platform service.
 */
@Component({
  selector: 'app-water-citizen',
  standalone: true,
  imports: [
    AskDialogComponent, WaterCitizenNoticesComponent,
    OweComponent, ItemListComponent, ServiceTilesComponent, EmptyStateComponent, PtxOutcomeComponent, WaterDocumentComponent,
    WaterCitizenDashboardComponent, WaterCitizenApplyComponent, WaterCitizenComplaintComponent, WaterCitizenFindComponent, WaterCitizenAnswerComponent, WaterKnownProblemsComponent,
    WaterCitizenPayComponent, WaterCitizenReadingComponent, WaterCitizenSupplyComponent, WaterCitizenTripsComponent,
  ],
  templateUrl: './water-citizen.component.html',
})
export class WaterCitizenComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part chosen in the sidebar (the :view of the route). */
  @Input() set part(v: string) {
    this.view.set(PARTS.includes(v) ? v : 'connection');
    this.bill.set(null);
    this.notice.set(null);
  }
  readonly water = inject(WaterService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  readonly i18n = inject(WaterI18nService);

  readonly view = signal<string>('connection');
  readonly account = signal<any>(null);
  readonly bill = signal<WaterBill | null>(null);
  readonly notice = signal<PtxOutcome | null>(null);
  /** The citizen's properties (from Property Tax) and the water connection on each, loaded as soon as the portal opens. */
  readonly mine = signal<{ enabled: boolean; properties: any[]; connections: any[] } | null>(null);
  /** Its sewer, notices, settlement offer and the like. */
  readonly service = signal<CitizenServiceAnswer | null>(null);
  readonly asking = signal<Ask | null>(null);
  /** The property whose details fill in the application form. */
  readonly applyProperty = signal<any>(null);
  /** The mobile that proved the open connection. */
  mobile = '';

  ngOnInit(): void {
    // ?consumerNo= (the City Map's Pay button) opens that connection; the server lets a citizen open it only when it is on
    // one of their own properties, else the portal asks for the registered mobile as usual
    const linked = this.route.snapshot.queryParamMap.get('consumerNo');
    if (linked) {
      this.lookup(linked, '');
      this.loadMine(false);
      return;
    }
    // the connection found earlier in this tab is looked up again, so a refresh does not ask for it twice
    let restored = false;
    try {
      const saved = JSON.parse(sessionStorage.getItem(FOUND_KEY) || 'null');
      if (saved?.consumerNo) {
        this.lookup(saved.consumerNo, saved.mobile || '', true);
        restored = true;
      }
    } catch {
      /* nothing saved, or storage blocked: the citizen enters it again */
    }
    this.loadMine(!restored);
  }

  /**
   * The properties this citizen has in Property Tax, and the water connection on each. When nothing was chosen yet and a
   * connection is found, it opens by itself: the citizen does not type a consumer number or a mobile.
   */
  private loadMine(openFirst: boolean): void {
    this.water.get('/citizen/my-connections').subscribe({
      next: (m) => {
        this.mine.set(m);
        if (openFirst && !this.account() && m.connections?.length) this.lookup(m.connections[0].consumerNo, m.connections[0].contactMobile || '');
      },
      error: () => this.mine.set({ enabled: false, properties: [], connections: [] }),
    });
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  title(): string {
    switch (this.view()) {
      case 'pay': return this.L('Pay my bill', 'బిల్లు చెల్లించండి');
      case 'bills': return this.L('Bills and receipts', 'బిల్లులు, రసీదులు');
      case 'reading': return this.L('Send meter reading', 'మీటర్ రీడింగ్ పంపండి');
      case 'supply': return this.L('Water supply times', 'నీటి సరఫరా సమయాలు');
      case 'complaints': return this.L('My complaints', 'నా ఫిర్యాదులు');
      default: return greetingText(this.account()?.consumerName || '', this.i18n.lang());
    }
  }

  // ---- finding a connection -------------------------------------------------------------------------------------

  lookup(consumerNo: string, mobile: string, quiet = false): void {
    this.notice.set(null);
    this.water.get('/citizen/lookup', { consumerNo: consumerNo.trim().toUpperCase(), mobile }).subscribe({
      next: (a) => {
        this.mobile = mobile;
        this.account.set(a);
        this.save();
        this.loadService();
      },
      error: (e) => {
        if (quiet) this.forget();
        else this.notice.set({ tone: 'error', text: `The connection could not be opened: ${errorText(e)}` });
      },
    });
  }

  findOther(f: { consumerNo: string; mobile: string }): void {
    this.lookup(f.consumerNo, f.mobile);
  }

  readonly mineItems = computed<PjItem[]>(() => {
    const m = this.mine();
    if (!m) return [];
    const out: PjItem[] = [];
    for (const p of m.properties || []) {
      const on = (m.connections || []).filter((c) => (p.consumerNos || []).includes(c.consumerNo));
      if (!on.length) {
        out.push({ id: `a:${p.upin}`, title: p.address, sub: this.L('No water connection yet. Apply for one.', 'ఇంకా నీటి కనెక్షన్ లేదు. దరఖాస్తు చేయండి.') });
      }
      for (const c of on) {
        const owes = c.dues.netPayable > 0;
        const late = owes && c.dues.arrears > 0;
        const state: BillState = !owes ? 'paid' : late ? 'late' : 'due';
        out.push({ id: `c:${c.consumerNo}`, title: p.address, sub: `${this.L('Water connection', 'నీటి కనెక్షన్')} ${c.consumerNo}`,
          value: owes ? moneyExact(c.dues.netPayable) : '', tag: billStateText(state, this.i18n.lang()), tone: BILL_TONE[state] });
      }
    }
    return out;
  });

  openMineItem(item: PjItem): void {
    const key = item.id.slice(2);
    if (item.id.startsWith('a:')) {
      this.applyFor((this.mine()?.properties || []).find((p) => p.upin === key));
      return;
    }
    const c = (this.mine()?.connections || []).find((x) => x.consumerNo === key);
    if (c) this.lookup(c.consumerNo, c.contactMobile || '');
  }

  /** Another connection: lists the citizen's own properties and asks for a consumer number and mobile for any other. */
  private change(): void {
    this.forget();
    this.account.set(null);
    this.service.set(null);
    this.bill.set(null);
    this.go('connection');
  }

  // ---- the open connection --------------------------------------------------------------------------------------

  readonly due = computed<number>(() => Math.max(0, this.account()?.dues.netPayable || 0));

  /** The bills, newest first. What is unpaid comes from the account's own dues, placed on the newest bills first. */
  private readonly lines = computed<BillLine[]>(() => {
    const a = this.account();
    if (!a) return [];
    const bills = [...(a.bills || [])].sort((x: any, y: any) => y.periodFrom.localeCompare(x.periodFrom));
    const unpaid = unpaidByBill(bills.map((b: any) => ({ amount: b.currentDemand })), a.dues.current + a.dues.arrears - (a.dues.advanceHeld || 0));
    return bills.map((bill: any, i: number) => ({ bill, unpaid: unpaid[i], state: billState(unpaid[i], bill.dueDate) }));
  });

  private readonly unpaidLines = computed(() => this.lines().filter((l) => l.state !== 'paid'));

  readonly dueTag = computed<{ text: string; tone: PjTone }>(() => {
    const state: BillState = this.due() <= 0 ? 'paid' : this.unpaidLines().some((l) => l.state === 'late') ? 'late' : 'due';
    return { text: billStateText(state, this.i18n.lang()), tone: BILL_TONE[state] };
  });

  readonly dueLine = computed<string>(() => {
    const a = this.account();
    if (!a) return '';
    if (this.due() <= 0) return this.L('Everything is paid. Thank you.', 'అన్నీ చెల్లించారు. ధన్యవాదాలు.');
    const list = this.unpaidLines();
    const oldest = list[list.length - 1];
    const out: string[] = [];
    if (!oldest) out.push(this.L('These are charges other than your monthly bills.', 'ఇవి నెలవారీ బిల్లులు కాని ఛార్జీలు.'));
    else {
      const n = list.length === 1 ? this.L('1 bill', '1 బిల్లు') : this.L(`${list.length} bills`, `${list.length} బిల్లులు`);
      out.push(oldest.state === 'late'
        ? this.L(`${n} to pay. The oldest was due on ${dateText(oldest.bill.dueDate)}.`, `${n} చెల్లించాలి. పాత బిల్లు గడువు ${dateText(oldest.bill.dueDate)}.`)
        : this.L(`${n} to pay by ${dateText(oldest.bill.dueDate)}.`, `${n} ${dateText(oldest.bill.dueDate)} లోపు చెల్లించాలి.`));
    }
    const extras = (a.dues.penalty || 0) + (a.dues.fees || 0);
    if (extras > 0) out.push(this.L(`Includes ${moneyExact(extras)} in late fees and charges.`, `ఇందులో ${moneyExact(extras)} ఆలస్య రుసుము, ఛార్జీలు.`));
    return out.join(' ');
  });

  readonly billItems = computed<PjItem[]>(() => {
    const lang = this.i18n.lang();
    return this.lines().map((l) => {
      const [y, m] = l.bill.periodFrom.slice(0, 10).split('-').map(Number);
      const month = new Date(y, m - 1, 1).toLocaleDateString(lang === 'te' ? 'te-IN' : 'en-IN', { month: 'long', year: 'numeric' });
      const date = dateText(l.bill.dueDate);
      const sub = l.state === 'late' ? this.L(`Was due ${date}`, `గడువు ${date}`) : l.state === 'due' ? this.L(`Pay by ${date}`, `${date} లోపు చెల్లించండి`)
        : this.L(`Due date ${date}`, `గడువు ${date}`);
      return { id: l.bill.billNo, title: this.L(`${month} bill`, `${month} బిల్లు`), sub, value: moneyExact(l.bill.currentDemand),
        tag: billStateText(l.state, lang), tone: BILL_TONE[l.state] };
    });
  });

  readonly receiptItems = computed<PjItem[]>(() => (this.account()?.receipts || []).map((r: any) => ({
    id: r.receiptNo, title: dateText(r.date), sub: `${r.receiptNo} · ${modeText(r.mode)}`, value: moneyExact(r.amount),
    tag: r.status && r.status !== 'VALID' ? this.L('Cancelled', 'రద్దు') : '', tone: 'problem' as const,
  })));

  readonly complaintItems = computed<PjItem[]>(() => (this.account()?.complaints || []).map((c: any) => this.complaintItem(c)));
  readonly openComplaintItems = computed<PjItem[]>(() => (this.account()?.complaints || []).filter((c: any) => c.status !== 'CLOSED').map((c: any) => this.complaintItem(c)));

  /** Closed ones still asking whether the problem is over. */
  readonly toAnswer = computed<WaterComplaint[]>(() => (this.account()?.complaints || []).filter((c: WaterComplaint) => c.canAnswer));

  answered(fixed: boolean): void {
    this.notice.set({ tone: 'ok', text: fixed ? this.L('Thank you. Good to know it is fixed.', 'ధన్యవాదాలు. సమస్య తీరినందుకు సంతోషం.') : this.L('It is open again. The crew is told.', 'మళ్లీ తెరిచాం. సిబ్బందికి తెలియజేశాం.') });
    this.refresh();
  }

  private complaintItem(c: any): PjItem {
    const tag = waterComplaintTag(c);
    const note = c.status === 'CLOSED' ? c.closingRemark || '' : c.slaDueAt ? `${this.L('Answer by', 'జవాబు గడువు')} ${dateText(c.slaDueAt)}` : '';
    return { id: c.complaintNo, title: callName(c, this.i18n.lang(), (k) => this.i18n.t(k)), sub: [c.complaintNo, note].filter((x) => x).join(' · '), tag: tag.text, tone: tag.tone };
  }

  readonly services = computed<PjService[]>(() => {
    const a = this.account();
    if (!a) return [];
    const list: PjService[] = [
      { id: 'pay', icon: 'ri-hand-coin-line', title: this.L('Pay my bill', 'బిల్లు చెల్లించండి'), sub: this.L('All of it or a part', 'మొత్తం లేదా కొంత') },
      { id: 'bills', icon: 'ri-bill-line', title: this.L('Bills and receipts', 'బిల్లులు, రసీదులు'), sub: this.L('As printed, to keep', 'ముద్రించినట్లుగా') },
    ];
    if (a.isMetered && a.status === 'ACTIVE' && this.can('reading.self')) {
      list.push({ id: 'reading', icon: 'ri-dashboard-3-line', title: this.L('Send meter reading', 'మీటర్ రీడింగ్ పంపండి'), sub: this.L('With a photo of the meter', 'మీటర్ ఫోటోతో') });
    }
    if (this.can('complaint.create')) {
      list.push({ id: 'complaints', icon: 'ri-feedback-line', title: this.L('Report a problem', 'సమస్య తెలపండి'), sub: this.L('Leak, no supply or billing', 'లీకేజ్, నీరు రాకపోవడం లేదా బిల్లు'),
        count: (a.complaints || []).filter((c: any) => c.status !== 'CLOSED').length });
    }
    const s = this.service();
    if (s?.sewerAvailable && a.status === 'ACTIVE' && this.can('application.create')) {
      list.push({ id: 'sewer', icon: 'ri-node-tree', title: this.L('Join the sewer', 'మురుగు కాలువకు కలపండి'),
        sub: s.sewer?.connectBy ? this.L(`Before ${dateText(s.sewer.connectBy)}`, `${dateText(s.sewer.connectBy)} లోపు`) : this.L('It is ready in your street', 'మీ వీధిలో సిద్ధంగా ఉంది') });
    }
    if (s?.specialReading.canAsk) {
      const fee = moneyExact(s.specialReading.fee);
      list.push({ id: 'special', icon: 'ri-calendar-check-line', title: this.L('Ask for a reading', 'రీడింగ్ కోరండి'), sub: this.L(`On a day you choose, ${fee}`, `మీరు కోరిన రోజున, ${fee}`) });
    }
    if (a.supply) list.push({ id: 'supply', icon: 'ri-time-line', title: this.L('Supply times', 'సరఫరా సమయాలు'), sub: this.L('Shutdowns and water tests too', 'నిలిపివేతలు, నీటి పరీక్షలు') });
    if (this.can('trip.book')) list.push({ id: 'vehicles', icon: 'ri-truck-line', title: this.L('Tanker or septic tank', 'ట్యాంకర్ లేదా సెప్టిక్ ట్యాంక్'), sub: this.L('Book a vehicle and follow it', 'వాహనం బుక్ చేసి చూడండి') });
    if (this.can('application.create')) {
      const without = (this.mine()?.properties || []).filter((p) => !(p.consumerNos || []).length);
      for (const p of without) list.push({ id: `apply:${p.upin}`, icon: 'ri-file-add-line', title: this.L('Apply for a connection', 'కనెక్షన్‌కు దరఖాస్తు'), sub: p.address });
      if (!without.length) list.push({ id: 'apply', icon: 'ri-file-add-line', title: this.L('New connection', 'కొత్త కనెక్షన్'), sub: this.L('Apply in five short steps', 'ఐదు చిన్న దశల్లో దరఖాస్తు') });
    }
    list.push({ id: 'change', icon: 'ri-arrow-left-right-line', title: this.L('Another connection', 'మరో కనెక్షన్'), sub: this.L('Find or switch to it', 'కనుగొనండి లేదా మారండి') });
    list.push({ id: 'map', icon: 'ri-map-2-line', title: this.L('City Map', 'నగర పటం'), sub: this.L('See your connection on the map', 'పటంలో మీ కనెక్షన్ చూడండి') });
    return list;
  });

  /** The meter readings the recent bills were worked out from. */
  readonly readingItems = computed<PjItem[]>(() => this.billItems()
    .map((item, i) => ({ item, bill: this.lines()[i]?.bill }))
    .filter((x) => x.bill && x.bill.currentReading !== null && x.bill.currentReading !== undefined)
    .map((x) => ({ id: x.item.id, title: x.item.title, sub: this.L(`From ${x.bill.previousReading} to ${x.bill.currentReading}`, `${x.bill.previousReading} నుండి ${x.bill.currentReading}`),
      value: `${Math.round(x.bill.consumptionKl * 10) / 10} kL` })));

  /** Whose booking it is, when a connection is open. */
  readonly bookFor = computed(() => {
    const a = this.account();
    return a ? { consumerNo: a.consumerNo, mobile: this.mobile, address: a.address } : {};
  });

  private can(p: string): boolean {
    return !!this.access?.permissions.includes(p);
  }

  act(id: string): void {
    if (id.startsWith('apply:')) this.applyFor((this.mine()?.properties || []).find((p) => p.upin === id.slice(6)));
    else if (id === 'apply') this.applyFor(null);
    else if (id === 'change') this.change();
    else if (id === 'special') this.asking.set(specialReadingAsk(this.account().consumerNo, this.mobile, this.service()!.specialReading.fee, this.i18n.lang() === 'te'));
    else if (id === 'sewer') this.asking.set(changeAsk('SEWER_CONNECTION', { ...this.account(), service: this.service() }, this.access, { te: this.i18n.lang() === 'te', channel: 'PORTAL' }));
    else if (id === 'map') this.router.navigate(['/gis'], { queryParams: { focus: `connection:${this.account().consumerNo}` } });
    else this.go(id);
  }

  /** Opens the application with the property's details already filled in. */
  private applyFor(property: any): void {
    this.applyProperty.set(property || null);
    this.go('apply');
  }

  go(part: string): void {
    this.router.navigate(['/modules/wtr', 'citizen', part]);
  }

  /** The consumer's own bill, with the verification QR and the UPI QR. */
  showBill(billNo: string): void {
    this.water.get<WaterBill>(`/citizen/bill/${encodeURIComponent(billNo)}`, { consumerNo: this.account().consumerNo, mobile: this.mobile })
      .subscribe({ next: (full) => this.bill.set(full), error: (e) => this.notice.set({ tone: 'error', text: `The bill could not be opened: ${errorText(e)}` }) });
  }

  refresh(): void {
    this.water.get('/citizen/lookup', { consumerNo: this.account().consumerNo, mobile: this.mobile }).subscribe({
      next: (a) => { this.account.set(a); this.loadService(); },
      error: (e) => this.notice.set({ tone: 'warn', text: `The page could not be refreshed: ${errorText(e)}` }),
    });
  }

  /** Without it the page still works: these are extra cards and services. */
  private loadService(): void {
    const { consumerNo } = this.account();
    this.water.get<CitizenServiceAnswer>('/citizen/service', { consumerNo, mobile: this.mobile }).subscribe({
      next: (s) => { if (this.account()?.consumerNo === consumerNo) this.service.set(s); },
      error: () => this.service.set(null),
    });
  }

  /** Answer to a notice or a case, from its card. */
  answer(e: { kind: 'notice' | 'case'; no: string }): void {
    this.asking.set(noticeAsk(e.kind, e.no, this.mobile, this.i18n.lang() === 'te'));
  }

  asked(done: { text: string } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.notice.set({ tone: 'ok', text: done.text });
    this.refresh();
  }

  private save(): void {
    try {
      sessionStorage.setItem(FOUND_KEY, JSON.stringify({ consumerNo: this.account().consumerNo, mobile: this.mobile }));
    } catch {
      /* storage blocked: the citizen enters it again after a refresh */
    }
  }

  private forget(): void {
    try {
      sessionStorage.removeItem(FOUND_KEY);
    } catch {
      /* nothing to clear */
    }
  }
}

/** How the money was paid, in words. */
function modeText(mode: string): string {
  const m = (mode || '').toUpperCase();
  if (['UPI', 'BBPS', 'DD', 'NEFT', 'RTGS'].includes(m)) return m;
  const words = m.replace(/_/g, ' ').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
