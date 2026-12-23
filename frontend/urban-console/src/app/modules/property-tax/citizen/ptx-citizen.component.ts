import { Component, HostListener, ElementRef, Input, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { APP_VERSION } from '../../../core/constants/version';
import { Certificate, CitizenAccount, DemandNotice, PtxAccess, PtxCase, Receipt } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { BILL_TONE, BillState, billState, billStateText, greetingText, unpaidByBill } from '../../../shared/citizen/citizen-dues';
import { ItemListComponent, OweComponent, PjItem, PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import { EmptyStateComponent, PjTone, SkeletonComponent } from '../../../shared/ui';
import { PtxCalcSheetComponent } from '../shared/ptx-calc-sheet.component';
import { PtxDocumentComponent } from '../shared/ptx-document.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { PtxCitizenDashboardComponent, DashOpen, DashProperty } from './ptx-citizen-dashboard.component';
import { PtxCitizenApplyComponent } from './dialogs/citizen-apply/ptx-citizen-apply.component';
import { PtxCitizenCaseComponent } from './dialogs/citizen-case/ptx-citizen-case.component';
import { PtxCitizenComplaintComponent } from './dialogs/citizen-complaint/ptx-citizen-complaint.component';
import { PtxCitizenLookupComponent } from './dialogs/citizen-lookup/ptx-citizen-lookup.component';
import { PtxCitizenMessagesComponent } from './dialogs/citizen-messages/ptx-citizen-messages.component';
import { PtxCitizenNoticesComponent } from './dialogs/citizen-notices/ptx-citizen-notices.component';
import { PtxCitizenRoomsComponent } from './dialogs/citizen-rooms/ptx-citizen-rooms.component';
import { PtxCitizenPayComponent } from './dialogs/citizen-pay/ptx-citizen-pay.component';
import { PtxCitizenMapDialogComponent } from './ptx-citizen-map-dialog.component';
import { errorText, todayIso } from '../ptx-utils';

/** Pages of the portal. 'home' lists the citizen's properties; the rest belong to the property that is open. */
type Page = 'home' | 'add' | 'find' | 'track' | 'property' | 'pay' | 'bills' | 'tax' | 'certs' | 'apply' | 'complaint' | 'requests' | 'doc' | 'utility' | 'notices' | 'rooms' | 'messages';

type UtilityKind = 'ELECTRICITY' | 'WATER';

/** A preview of the other house bills (PT-IR-06: Water & Utility Billing is Module 2, not yet linked). Made up from the UPIN, so it looks the same each visit. */
interface UtilityBill {
  kind: UtilityKind;
  consumerNo: string;
  billNo: string;
  period: string;
  units: number;
  amount: number;
  dueDate: string;
  paid: boolean;
  history: { period: string; units: number; amount: number; paidOn: string }[];
}

/** Same key as the staff menu, so the collapsed / expanded choice is shared. */
/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

interface MyProperty {
  upin: string;
  oldAssessmentNo: string | null;
  doorNo: string | null;
  address: string;
  wardNumber: number | null;
  wardName: string | null;
  ownerNames: string;
  status: string;
  totalDue: number;
  payNow: number;
  mobileNumber: string;
  latitude: number | null;
  longitude: number | null;
  /** Something owed is past its due date. */
  overdue: boolean;
  /** The next due date, when something is owed and not yet late. */
  dueBy: string | null;
  /** OWN: the citizen's own property. OTHER: a family/friend's property they chose to keep after paying for it. */
  relation: 'OWN' | 'OTHER';
  /** Show-cause notices waiting for the owner's answer. */
  toAnswer?: { caseNo: string; purposeName: string; purposeNameTe: string; replyUntil: string | null }[];
}

/**
 * Citizen portal, separate from the staff screens and built for ease of use (SRS 3.1.1), on the layout both citizen portals
 * share (spec 7.3): greeting, what is owed with one Pay button, the state of each property or bill, then what else can be
 * done. A property is proved once (property number and the owner's registered mobile) and stays listed. Telugu / English.
 */
@Component({
  selector: 'app-ptx-citizen',
  standalone: true,
  imports: [
    IconComponent, OweComponent, ItemListComponent, ServiceTilesComponent, EmptyStateComponent, SkeletonComponent, PtxOutcomeComponent,
    PtxCalcSheetComponent, PtxDocumentComponent, PtxCitizenDashboardComponent, PtxCitizenMapDialogComponent, PtxCitizenApplyComponent,
    PtxCitizenCaseComponent, PtxCitizenComplaintComponent, PtxCitizenLookupComponent, PtxCitizenPayComponent,
    PtxCitizenNoticesComponent, PtxCitizenRoomsComponent, PtxCitizenMessagesComponent,
  ],
  templateUrl: './ptx-citizen.component.html',
})
export class PtxCitizenComponent implements OnInit, OnDestroy {
  @Input({ required: true }) access!: PtxAccess;
  @Input() displayName = '';
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private host = inject(ElementRef<HTMLElement>);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  /** A property to open as soon as the list loads: ?upin= from the City Map's Pay button. */
  private openUpin: string | null = null;
  i18n = inject(PtxI18nService);
  /** Version and build shown at the foot of the menu, as in the platform's admin sidebar. */
  readonly appVersion = APP_VERSION;
  readonly date = dateText;
  readonly exact = moneyExact;

  page = signal<Page>('home');
  mine = signal<MyProperty[] | null>(null);
  acct = signal<CitizenAccount | null>(null);
  /** Whether the open property is saved under this sign-in. */
  saved = signal(false);
  receipt = signal<Receipt | null>(null);
  bill = signal<DemandNotice | null>(null);
  cert = signal<Certificate | null>(null);
  docKind = signal<'RECEIPT' | 'DEMAND' | 'CERTIFICATE'>('RECEIPT');
  taxSheets = signal<any[]>([]);
  tracked = signal<PtxCase | null>(null);
  readonly notice = signal<PtxOutcome | null>(null);
  /** Set to show one property pinned on the map; null elsewhere. */
  mapProperty = signal<MyProperty | null>(null);
  /** Electricity/water bill preview (page 'utility'); made up locally, not from a server. */
  utilityBill = signal<UtilityBill | null>(null);
  busy = signal(false);
  /** Left menu: a slide-over drawer below 1024px, beside the page above it (where it can shrink to icons). */
  drawerOpen = signal(false);
  /** Escape closes the menu drawer on phones and tablets. */
  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }
  /** True (the default) while the menu is icons that open on hover; false when pinned open. */
  rail = signal<boolean>(this.stored(PIN_KEY) !== '1');

  number = '';
  mobile = '';
  trackNo = '';
  trackMobile = '';
  private backTo: Page = 'property';
  /** A bill to open as soon as the property has loaded. */
  private billToOpen = '';

  // the menu button in the shared top bar asks Property Tax to open its menu
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  ngOnInit(): void {
    window.addEventListener('urban:ptx-nav', this.drawerHandler);
    this.openUpin = this.route.snapshot.queryParamMap.get('upin');
    this.loadMine();
  }

  ngOnDestroy(): void {
    window.removeEventListener('urban:ptx-nav', this.drawerHandler);
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    this.store(PIN_KEY, this.rail() ? '0' : '1');
  }

  /** The menu entry to light up: a bill, receipt or certificate belongs to the page it was opened from, paying to the property. */
  isPage(p: Page): boolean {
    const cur = this.page() === 'doc' ? this.backTo : this.page() === 'pay' ? 'property' : this.page();
    return cur === p;
  }

  private stored(k: string): string | null {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  }

  private store(k: string, v: string): void {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* private mode: the choice is just not remembered */
    }
  }

  /** English or Telugu text for the few portal phrases that are not in the shared dictionary. */
  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  greeting(): string {
    return greetingText(this.displayName, this.i18n.lang());
  }

  /** The portal scrolls inside its page area beside the menu, so a new page starts at its top. Also closes the menu drawer. */
  private toTop(): void {
    this.drawerOpen.set(false);
    (this.host.nativeElement as HTMLElement).querySelector('.ptx-main')?.scrollTo({ top: 0 });
  }

  private fail = (e: unknown) => {
    this.busy.set(false);
    this.notice.set({ tone: 'error', text: errorText(e) });
  };

  private say(text: string): void {
    this.notice.set({ tone: 'ok', text });
  }

  private q() {
    return { number: this.acct()?.property.upin || this.number.trim(), mobile: this.mobile };
  }

  // ---- your properties ----
  loadMine(): void {
    this.ptx.get<MyProperty[]>('/citizen/my-properties').subscribe({
      next: (r) => {
        this.mine.set(r);
        const wanted = this.openUpin && r.find((p) => p.upin === this.openUpin);
        this.openUpin = null;
        if (wanted) this.openMine(wanted);
      },
      error: (e) => { this.mine.set([]); this.fail(e); },
    });
  }

  /** The City Map, opened on the property being looked at, or on all of the citizen's places. */
  openMap(upin?: string): void {
    this.drawerOpen.set(false);
    this.router.navigate(['/gis'], upin ? { queryParams: { focus: `property:${upin}` } } : {});
  }

  // ---- the home page ----
  readonly mineOwn = computed(() => (this.mine() || []).filter((p) => p.relation !== 'OTHER'));
  readonly mineOther = computed(() => (this.mine() || []).filter((p) => p.relation === 'OTHER'));
  readonly totalDue = computed(() => this.mineOwn().reduce((n, p) => n + Math.max(0, p.totalDue), 0));
  private readonly owing = computed(() => this.mineOwn().filter((p) => p.totalDue > 0));
  /** The property the home page's Pay button opens: a late one first, then the largest. */
  private readonly payFirst = computed(() => [...this.owing()].sort((x, y) => Number(y.overdue) - Number(x.overdue) || y.totalDue - x.totalDue)[0] || null);

  homeTag(): { text: string; tone: PjTone } {
    return this.tagFor(this.totalDue(), this.owing().some((p) => p.overdue));
  }

  homeLine(): string {
    const owing = this.owing();
    if (!owing.length) return this.L('Nothing is due on your properties. Thank you for paying on time.', 'మీ ఆస్తులపై బకాయి లేదు. సకాలంలో చెల్లించినందుకు ధన్యవాదాలు.');
    if (owing.length > 1) return this.L(`Across ${owing.length} properties.`, `${owing.length} ఆస్తులపై.`);
    const p = owing[0];
    if (p.overdue) return this.L('Part of this is past its due date.', 'దీనిలో కొంత గడువు దాటింది.');
    return p.dueBy ? this.L(`Pay by ${dateText(p.dueBy)}.`, `${dateText(p.dueBy)} లోపు చెల్లించండి.`) : '';
  }

  homePayLabel(): string {
    const p = this.payFirst();
    if (!p) return '';
    return this.owing().length > 1 ? this.L(`Pay for ${p.doorNo || p.upin}`, `${p.doorNo || p.upin} కోసం చెల్లించండి`) : this.i18n.t('payNow');
  }

  payFromHome(): void {
    const p = this.payFirst();
    if (p) this.openMine(p, 'pay');
  }

  private tagFor(due: number, late: boolean): { text: string; tone: PjTone } {
    const state: BillState = due <= 0 ? 'paid' : late ? 'late' : 'due';
    return { text: billStateText(state, this.i18n.lang()), tone: BILL_TONE[state] };
  }

  propertyItems(list: MyProperty[]): PjItem[] {
    return list.map((p) => {
      const tag = this.tagFor(p.totalDue, p.overdue);
      return { id: p.upin, title: p.doorNo || p.upin, sub: p.address, value: p.totalDue > 0 ? moneyExact(p.totalDue) : '', tag: tag.text, tone: tag.tone };
    });
  }

  /** Notices on the citizen's own properties that need an answer, the nearest last date first. */
  readonly noticesToAnswer = computed<PjItem[]>(() => this.mineOwn()
    .flatMap((p) => (p.toAnswer || []).map((n) => ({ p, n })))
    .sort((x, y) => (x.n.replyUntil || '9999').localeCompare(y.n.replyUntil || '9999'))
    .map(({ p, n }) => {
      const place = p.doorNo || p.address;
      return {
        id: `${p.upin}|${n.caseNo}`,
        title: this.L(n.purposeName, n.purposeNameTe),
        sub: n.replyUntil ? this.L(`${place}. Answer by ${dateText(n.replyUntil)}.`, `${place}. ${dateText(n.replyUntil)} లోపు సమాధానం ఇవ్వండి.`) : place,
        value: '', tag: this.L('Needs your answer', 'మీ సమాధానం కావాలి'), tone: 'pending' as PjTone,
      };
    }));

  openNotice(id: string): void {
    const p = this.mineOwn().find((m) => m.upin === id.split('|')[0]);
    if (p) this.openMine(p, 'notices');
  }

  openItem(upin: string): void {
    const p = (this.mine() || []).find((m) => m.upin === upin);
    if (p) this.openMine(p);
  }

  readonly homeServices = computed<PjService[]>(() => [
    { id: 'add', icon: 'ri-add-line', title: this.L('Add a property', 'ఆస్తిని జోడించండి'), sub: this.L('Keep it on your account', 'మీ ఖాతాలో ఉంచండి') },
    { id: 'find', icon: 'ri-hand-coin-line', title: this.L('Pay for another property', 'మరో ఆస్తికి చెల్లించండి'), sub: this.L('For family or a friend', 'కుటుంబం లేదా స్నేహితుల కోసం') },
    { id: 'track', icon: 'ri-route-line', title: this.i18n.t('citizenTrack'), sub: this.L('With the number you were given', 'మీకు ఇచ్చిన సంఖ్యతో') },
    { id: 'map', icon: 'ri-map-2-line', title: this.L('City Map', 'నగర పటం'), sub: this.L('See your places on the map', 'పటంలో మీ ప్రదేశాలు చూడండి') },
  ]);

  homeAct(id: string): void {
    if (id === 'map') this.openMap();
    else this.show(id as Page);
  }

  addProperty(f: { number: string; mobile: string }): void {
    this.busy.set(true);
    this.ptx.post<any>('/citizen/my-properties', { number: f.number, mobileNumber: f.mobile }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.goHome();
        this.say(r.message);
      },
      error: this.fail,
    });
  }

  findOther(f: { number: string; mobile: string }): void {
    this.number = f.number;
    this.mobile = f.mobile;
    this.find();
  }

  async removeProperty(upin: string): Promise<void> {
    const ok = await this.dialog.confirm({ title: this.L('Remove from your account?', 'మీ ఖాతా నుండి తొలగించాలా?'),
      message: this.L(`${upin} will no longer be listed here. You can add it again any time.`, `${upin} ఇక్కడ కనిపించదు. ఎప్పుడైనా మళ్లీ జోడించవచ్చు.`) });
    if (!ok) return;
    this.ptx.delete(`/citizen/my-properties/${encodeURIComponent(upin)}`).subscribe({
      next: () => this.goHome(),
      error: this.fail,
    });
  }

  openMine(p: MyProperty, then: Page = 'property'): void {
    this.number = p.upin;
    this.mobile = p.mobileNumber;
    this.find(true, then);
  }

  /** A click on a figure or a half-year of the chart: opens that property at the page it points to, or its bill. */
  fromDashboard(e: DashOpen): void {
    // the chart on the open property's own page: no need to load the property again
    if (this.page() === 'bills' && this.acct()?.property.upin === e.upin) {
      if (e.page === 'property') this.show('pay');
      else if (e.demandNo) this.showBill(e.demandNo);
      return;
    }
    const p = (this.mine() || []).find((m) => m.upin === e.upin);
    if (!p) return;
    const bill = e.page === 'bills' ? e.demandNo : '';
    this.billToOpen = bill || '';
    this.openMine(p, e.page === 'property' ? 'pay' : e.page);
  }

  saveThis(): void {
    this.busy.set(true);
    this.ptx.post<any>('/citizen/my-properties', { number: this.acct()!.property.upin, mobileNumber: this.mobile, relation: this.viewingRelation() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.set(true);
        this.say(r.message);
        this.loadMine();
      },
      error: this.fail,
    });
  }

  // ---- a property ----
  /** Set while looking up a property that is not (yet) saved, so Save, if pressed, saves it as this kind. */
  viewingRelation = signal<'OWN' | 'OTHER'>('OTHER');

  find(isSaved = false, then: Page = 'property', relation: 'OWN' | 'OTHER' = 'OTHER'): void {
    this.viewingRelation.set(relation);
    this.busy.set(true);
    this.notice.set(null);
    this.ptx.citizenAccount(this.number.trim(), this.mobile).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.acct.set(a);
        this.saved.set(isSaved || (this.mine() || []).some((m) => m.upin === a.property.upin));
        this.tracked.set(null);
        this.show(then);
        if (this.billToOpen) this.showBill(this.billToOpen);
        this.billToOpen = '';
      },
      error: this.fail,
    });
  }

  goHome(): void {
    this.acct.set(null);
    this.tracked.set(null);
    this.show('home');
    this.loadMine();
  }

  show(p: Page): void {
    this.notice.set(null);
    this.page.set(p);
    this.toTop();
  }

  back(): void {
    this.show(this.page() === 'doc' ? this.backTo : 'property');
  }

  refresh(): void {
    this.ptx.citizenAccount(this.q().number, this.mobile).subscribe({ next: (a) => this.acct.set(a), error: this.fail });
  }

  /** After money is taken: the property and the list on the home page are out of date. */
  afterPayment(): void {
    this.refresh();
    this.loadMine();
  }

  // ---- the open property ----
  private readonly lines = computed(() => {
    const a = this.acct();
    if (!a) return [];
    const demands = [...a.demands].sort((x, y) => y.dueDate.localeCompare(x.dueDate));
    const unpaid = unpaidByBill(demands, a.dues.netPayable);
    return demands.map((d, i) => ({ d, unpaid: unpaid[i], state: billState(unpaid[i], d.dueDate) }));
  });

  propertyTag(a: CitizenAccount): { text: string; tone: PjTone } {
    return this.tagFor(a.noDues ? 0 : a.payNow, a.dues.arrears > 0 || this.lines().some((l) => l.state === 'late'));
  }

  propertyLine(a: CitizenAccount): string {
    if (a.noDues) return this.L('You can download a no-dues certificate below.', 'క్రింద బకాయి లేని ధ్రువపత్రం పొందవచ్చు.');
    if (a.saving > 0) return `${this.i18n.t('citizenSaving')} ${moneyExact(a.saving)}`;
    if (a.dues.arrears > 0 || this.lines().some((l) => l.state === 'late')) return this.L('Part of this is past its due date.', 'దీనిలో కొంత గడువు దాటింది.');
    const next = this.lines().filter((l) => l.state === 'due').pop();
    return next ? this.L(`Pay by ${dateText(next.d.dueDate)}.`, `${dateText(next.d.dueDate)} లోపు చెల్లించండి.`) : '';
  }

  readonly billItems = computed<PjItem[]>(() => this.lines().map((l) => ({
    id: l.d.demandNo, title: l.d.periodLabel,
    sub: l.state === 'late' ? this.L(`Was due ${dateText(l.d.dueDate)}`, `గడువు ${dateText(l.d.dueDate)}`) : l.state === 'due'
      ? this.L(`Pay by ${dateText(l.d.dueDate)}`, `${dateText(l.d.dueDate)} లోపు చెల్లించండి`) : this.L(`Due date ${dateText(l.d.dueDate)}`, `గడువు ${dateText(l.d.dueDate)}`),
    value: moneyExact(l.d.amount), tag: billStateText(l.state, this.i18n.lang()), tone: BILL_TONE[l.state],
  })));

  readonly receiptItems = computed<PjItem[]>(() => (this.acct()?.receipts || []).map((r) => ({
    id: r.receiptNo, title: dateText(r.date), sub: `${r.receiptNo} · ${r.mode}`, value: moneyExact(r.amount),
    tag: r.status && r.status !== 'VALID' ? this.L('Cancelled', 'రద్దు') : '', tone: 'problem' as const,
  })));

  propertyServices(a: CitizenAccount): PjService[] {
    const list: PjService[] = [
      { id: 'bills', icon: 'ri-file-paper-2-line', title: this.L('Bills and receipts', 'బిల్లులు, రసీదులు'), sub: this.L('Every bill and payment', 'ప్రతి బిల్లు, చెల్లింపు') },
      { id: 'tax', icon: 'ri-calculator-line', title: this.i18n.t('howCalculated'), sub: this.L('Area, rate and every step', 'విస్తీర్ణం, రేటు, ప్రతి దశ') },
      { id: 'certs', icon: 'ri-award-line', title: this.L('Certificates', 'ధ్రువపత్రాలు'), sub: this.L('No dues, tax paid, NOC, extract', 'బకాయి లేని, పన్ను చెల్లింపు, NOC') },
      { id: 'apply', icon: 'ri-edit-2-line', title: this.i18n.t('citizenApply'), sub: this.L('Owner, use, floors or exemption', 'యజమాని, వినియోగం, అంతస్తులు') },
      { id: 'complaint', icon: 'ri-chat-new-line', title: this.L('Raise a complaint', 'ఫిర్యాదు చేయండి'), sub: this.L('Answered within a set time', 'నిర్ణీత సమయంలో జవాబు') },
      { id: 'requests', icon: 'ri-folder-open-line', title: this.L('Your requests', 'మీ అభ్యర్థనలు'), sub: this.L('Applications and complaints', 'దరఖాస్తులు, ఫిర్యాదులు'), count: this.requestCount(a) },
    ];
    if (a.showCauses?.length) list.unshift({ id: 'notices', icon: 'ri-mail-unread-line', title: this.L('Notices to you', 'మీకు వచ్చిన నోటీసులు'), sub: this.L('Read and answer them', 'చదివి సమాధానం ఇవ్వండి'), count: this.toAnswer(a) || undefined });
    if (this.isBuilding(a)) list.push({ id: 'rooms', icon: 'ri-hotel-bed-line', title: this.L('Declare guest rooms', 'అతిథి గదులు ప్రకటించండి'), sub: this.L('Homestay, guest house or PG', 'హోమ్‌స్టే, గెస్ట్ హౌస్ లేదా PG') });
    list.push({ id: 'messages', icon: 'ri-message-2-line', title: this.L('How we message you', 'మీకు సందేశాలు'), sub: this.L('Language, SMS or WhatsApp', 'భాష, SMS లేదా వాట్సాప్') });
    const p = (this.mine() || []).find((m) => m.upin === a.property.upin);
    if (p && p.latitude !== null && p.longitude !== null) list.push({ id: 'pin', icon: 'ri-map-pin-line', title: this.L('See it on the map', 'పటంలో చూడండి'), sub: this.L('Where it is recorded', 'నమోదైన స్థానం') });
    if (p) list.push({ id: 'remove', icon: 'ri-close-circle-line', title: this.L('Remove from my account', 'నా ఖాతా నుండి తొలగించు'), sub: this.L('You can add it again', 'మళ్లీ జోడించవచ్చు') });
    return list;
  }

  propertyAct(id: string): void {
    const upin = this.acct()!.property.upin;
    if (id === 'tax') this.showTax();
    else if (id === 'pin') this.mapProperty.set((this.mine() || []).find((m) => m.upin === upin) || null);
    else if (id === 'remove') this.removeProperty(upin);
    else this.show(id as Page);
  }

  /** The open property as the half-year chart wants it. Computed, so the chart reloads only when the account changes. */
  readonly dashProps = computed<DashProperty[]>(() => {
    const a = this.acct();
    return a ? [{ upin: a.property.upin, doorNo: a.property.doorNo, mobileNumber: this.mobile, totalDue: a.dues.netPayable, payNow: a.payNow }] : [];
  });

  private openDoc(kind: 'RECEIPT' | 'DEMAND' | 'CERTIFICATE'): void {
    this.backTo = this.page() === 'doc' ? this.backTo : this.page();
    this.docKind.set(kind);
    this.show('doc');
  }

  showReceipt(no: string): void {
    this.ptx.get<Receipt>(`/citizen/receipt/${encodeURIComponent(no)}`, this.q()).subscribe({ next: (r) => { this.receipt.set(r); this.openDoc('RECEIPT'); }, error: this.fail });
  }

  showBill(no: string): void {
    this.ptx.get<DemandNotice>(`/citizen/demand/${encodeURIComponent(no)}`, this.q()).subscribe({ next: (d) => { this.bill.set(d); this.openDoc('DEMAND'); }, error: this.fail });
  }

  showTax(): void {
    this.ptx.get<any[]>('/citizen/calculation', this.q()).subscribe({ next: (r) => { this.taxSheets.set(r); this.show('tax'); }, error: this.fail });
  }

  /** Opens a made-up electricity or water bill for this address, so it looks the same each time without a server. */
  showUtility(kind: UtilityKind): void {
    this.utilityBill.set(this.mockUtilityBill(kind));
    this.show('utility');
  }

  private mockUtilityBill(kind: UtilityKind): UtilityBill {
    const seed = [...(this.acct()?.property.upin || '')].reduce((n, c) => n + c.charCodeAt(0), 0);
    const elec = kind === 'ELECTRICITY';
    const units = (seed % 180) + (elec ? 60 : 8);
    const rate = elec ? 6.5 : 18;
    const months = ['Aug 2026', 'Sep 2026', 'Oct 2026'];
    return {
      kind, consumerNo: `${elec ? 'TSSPDCL' : 'GWMC-WTR'}-${100000 + (seed * 37) % 900000}`, billNo: `${elec ? 'EB' : 'WB'}-${2026000 + seed}`,
      period: months[2], units, amount: Math.round(units * rate + (elec ? 15 : 60)), dueDate: '2026-11-20', paid: false,
      history: months.slice(0, 2).reverse().map((period, i) => {
        const u = Math.max(1, units - (i + 1) * 7);
        return { period, units: u, amount: Math.round(u * rate + (elec ? 15 : 60)), paidOn: i === 0 ? '2026-10-18' : '2026-09-17' };
      }),
    };
  }

  payUtility(): void {
    const b = this.utilityBill();
    if (!b || b.paid || this.busy()) return;
    this.busy.set(true);
    setTimeout(() => {
      this.utilityBill.set({ ...b, paid: true, history: [{ period: b.period, units: b.units, amount: b.amount, paidOn: todayIso() }, ...b.history] });
      this.busy.set(false);
      this.say(this.L(`Paid - demo receipt ${b.billNo}-R. The real ${b.kind === 'ELECTRICITY' ? 'TSSPDCL' : 'Water Board'} payment is coming soon.`,
        `చెల్లించారు - డెమో రసీదు ${b.billNo}-R. నిజమైన చెల్లింపు త్వరలో వస్తుంది.`));
    }, 700);
  }

  readonly certItems = computed<PjItem[]>(() => {
    const a = this.acct();
    if (!a) return [];
    const ready = { tag: this.L('Ready now', 'ఇప్పుడే సిద్ధం'), tone: 'done' as const };
    const later = { tag: this.L('Not yet', 'ఇంకా లేదు'), tone: 'neutral' as const };
    return [
      { id: 'NO_DUES', title: this.i18n.t('citizenNoDues'), sub: a.noDues ? this.L('Shows that nothing is due', 'బకాయి లేదని చూపుతుంది') : this.L('Once everything is paid', 'అన్నీ చెల్లించాక'), ...(a.noDues ? ready : later) },
      { id: 'TAX_PAID', title: this.L('Tax-paid certificate', 'పన్ను చెల్లింపు ధ్రువపత్రం'), sub: this.L('What you have paid this year', 'ఈ సంవత్సరం చెల్లించింది'), ...ready },
      { id: 'ASSESSMENT_EXTRACT', title: this.L('Assessment extract', 'మదింపు సారం'), sub: this.L('The property as recorded', 'నమోదైన ఆస్తి వివరాలు'), ...ready },
      { id: 'NOC', title: this.L('No objection certificate', 'NOC'), sub: a.noDues ? this.L('For a sale or a bank loan', 'అమ్మకం లేదా బ్యాంక్ రుణానికి') : this.L('Once everything is paid', 'అన్నీ చెల్లించాక'), ...(a.noDues ? ready : later) },
    ];
  });

  readonly issuedItems = computed<PjItem[]>(() => (this.acct()?.certificates || []).map((c) => ({
    id: c.certificateNo, title: c.certificateNo, sub: `${this.i18n.t('validUntil')} ${dateText(c.validUntil)}`,
  })));

  getCertificate(id: string): void {
    if ((id === 'NO_DUES' || id === 'NOC') && !this.acct()!.noDues) {
      this.notice.set({ tone: 'warn', text: this.L('This certificate is issued once nothing is due on the property.', 'ఆస్తిపై బకాయి లేనప్పుడు ఈ ధ్రువపత్రం ఇవ్వబడుతుంది.') });
      return;
    }
    if (id === 'NO_DUES') this.noDues();
    else this.certificate(id as 'TAX_PAID' | 'ASSESSMENT_EXTRACT' | 'NOC');
  }

  private async certificate(certType: 'TAX_PAID' | 'ASSESSMENT_EXTRACT' | 'NOC'): Promise<void> {
    let purpose: string | null = null;
    if (certType === 'NOC') {
      purpose = await this.dialog.prompt({ title: 'No Objection Certificate', message: 'It is issued once nothing is due and no application is pending on the property.',
        inputLabel: 'What is it for?', placeholder: 'e.g. Sale of the property, bank loan', required: true });
      if (!purpose) return;
    }
    this.ptx.post<Certificate>('/citizen/certificates', { upin: this.acct()!.property.upin, certType, purpose, mobileNumber: this.mobile }).subscribe({
      next: (c) => { this.cert.set(c); this.openDoc('CERTIFICATE'); this.refresh(); },
      error: this.fail,
    });
  }

  private noDues(): void {
    this.ptx.post<Certificate>('/citizen/no-dues-certificate', { upin: this.acct()!.property.upin, mobileNumber: this.mobile }).subscribe({
      next: (c) => { this.cert.set(c); this.openDoc('CERTIFICATE'); this.refresh(); },
      error: this.fail,
    });
  }

  showCert(no: string): void {
    this.ptx.get<Certificate>(`/citizen/certificate/${encodeURIComponent(no)}`, this.q()).subscribe({ next: (c) => { this.cert.set(c); this.openDoc('CERTIFICATE'); }, error: this.fail });
  }

  // ---- applications and complaints ----
  trackCase(no: string): void {
    this.trackNo = no;
    this.trackMobile = this.mobile;
    this.track();
  }

  trackOther(f: { number: string; mobile: string }): void {
    this.trackNo = f.number;
    this.trackMobile = f.mobile;
    this.track();
  }

  track(): void {
    this.ptx.get<PtxCase>(`/citizen/cases/${encodeURIComponent(this.trackNo.trim())}`, { mobile: this.trackMobile }).subscribe({
      next: (c) => { this.notice.set(null); this.tracked.set(c); },
      error: (e) => { this.tracked.set(null); this.fail(e); },
    });
  }

  /** The application form closed: with a number when one was sent, so it can be followed. */
  onApplied(no: string | null): void {
    if (!no) {
      this.show('property');
      return;
    }
    this.show('requests');
    this.trackCase(no);
    this.refresh();
  }

  readonly caseItems = computed<PjItem[]>(() => (this.acct()?.cases || []).map((c) => ({
    id: c.applicationNo, title: c.type, sub: `${c.applicationNo} · ${c.statusText}`,
    tag: this.i18n.t(c.status), tone: c.status === 'COMPLETED' ? 'done' as const : c.status === 'REJECTED' ? 'problem' as const : 'pending' as const,
  })));

  readonly complaintItems = computed<PjItem[]>(() => (this.acct()?.complaints || []).map((c) => ({
    id: c.complaintNo, title: c.complaintNo, sub: dateText(c.createdAt),
    tag: c.status === 'RESOLVED' ? this.L('Resolved', 'పరిష్కరించబడింది') : this.L('Being looked into', 'పరిశీలనలో'),
    tone: c.status === 'RESOLVED' ? 'done' as const : 'pending' as const,
  })));

  trackComplaint(no: string): void {
    this.ptx.get<any>(`/citizen/complaints/${encodeURIComponent(no)}`, { mobile: this.mobile }).subscribe({
      next: (c) => this.say(`${c.categoryName}: ${c.statusText}`),
      error: this.fail,
    });
  }

  readonly historyItems = computed<PjItem[]>(() => {
    const b = this.utilityBill();
    if (!b) return [];
    return b.history.map((h) => ({ id: h.period + h.paidOn, title: h.period,
      sub: `${h.units} ${b.kind === 'ELECTRICITY' ? 'kWh' : 'kL'} · ${this.L('paid on', 'చెల్లించిన తేదీ')} ${dateText(h.paidOn)}`, value: moneyExact(h.amount) }));
  });

  /** Notices still waiting for the owner's answer. */
  toAnswer(a: CitizenAccount): number {
    return (a.showCauses || []).filter((n) => n.actions.includes('REPLY')).length;
  }

  isBuilding(a: CitizenAccount): boolean {
    return a.property.status === 'ACTIVE' && a.property.floors.length > 0;
  }

  answered(): void {
    this.say(this.L('Your answer was received. You will be told the decision by message.', 'మీ సమాధానం అందింది. నిర్ణయం సందేశం ద్వారా తెలియజేస్తాం.'));
    this.refresh();
  }

  messagesSaved(text: string): void {
    this.show('property');
    this.say(text);
    this.refresh();
  }

  requestCount(a: CitizenAccount): number {
    return (a.cases?.length || 0) + (a.complaints?.length || 0);
  }
}
