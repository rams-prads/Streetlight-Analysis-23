import { ItemListComponent, OweComponent, PjItem } from '../../shared/citizen/citizen-ui.components';
import { Component, computed, inject, signal } from '@angular/core';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PJ_FORMAT_PIPES } from '../../shared/format/pj-format.pipes';
import { moneyExact, moneyShort, moneyWhole, timeText } from '../../shared/format/pj-format';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { PJ_UI, PjFilterChip, PjFormError, PjSummaryRow, PjTask, PjTone, PjToastService } from '../../shared/ui';

/** A made-up property for the sample register. */
interface SampleProperty {
  number: string;
  owner: string;
  address: string;
  ward: string;
  billed: number;
  due: number;
  status: 'Paid' | 'Due' | 'Late';
}

const TONE: Record<SampleProperty['status'], PjTone> = { Paid: 'done', Due: 'pending', Late: 'problem' };

// Sample people and streets for the register. Made up for this page only; no city, ward or person is real.
const OWNERS = ['Ravi Kumar', 'Lakshmi Devi', 'Anil Reddy', 'Fatima Begum', 'Suresh Rao', 'Padma Sri', 'Mohammed Irfan',
  'Sunitha Rani', 'Venkat Naidu', 'Kavitha Goud', 'Rajesh Varma', 'Swapna Latha'];
const STREETS = ['Example Road', 'Sample Street', 'Demo Colony', 'Model Nagar'];

function sampleProperties(): SampleProperty[] {
  return Array.from({ length: 23 }, (_, i) => {
    const billed = 1800 + ((i * 7919) % 26000) + ((i * 37) % 100) / 100;
    const status: SampleProperty['status'] = i % 3 === 0 ? 'Paid' : i % 3 === 1 ? 'Due' : 'Late';
    const due = status === 'Paid' ? 0 : Math.round(billed * (status === 'Late' ? 1.1 : 1) * 100) / 100;
    return {
      number: `DEMO-P-${String(i + 1).padStart(4, '0')}`,
      owner: OWNERS[i % OWNERS.length],
      address: `House ${(i * 13) % 90 + 1}, ${STREETS[i % STREETS.length]}`,
      ward: `Ward ${(i % 4) + 1}`,
      billed,
      due,
      status,
    };
  });
}

type ListState = 'loaded' | 'loading' | 'empty' | 'failed';

/**
 * The component page (docs/PUROJAS_DESIGN_SYSTEM.md, phase 2): every shared component in every state, on sample data, so
 * the design can be reviewed in one place and screens can copy working examples. Everything here is made up.
 */
@Component({
  selector: 'app-design-system',
  standalone: true,
  imports: [IconComponent, PageHeaderComponent, OweComponent, ItemListComponent, ...PJ_UI, ...PJ_FORMAT_PIPES],
  templateUrl: './design-system.component.html',
  styleUrl: './design-system.component.scss',
})
export class DesignSystemComponent {
  readonly toast = inject(PjToastService);

  readonly sections = [
    ['ds-buttons', 'Buttons and links'], ['ds-fields', 'Text fields'], ['ds-choices', 'Choices'], ['ds-tags', 'Status tags'],
    ['ds-register', 'Register'], ['ds-summary', 'Summary list'], ['ds-figures', 'Figures'], ['ds-progress', 'Progress bars'],
    ['ds-tasks', 'Task list'], ['ds-citizen', 'Citizen portal'], ['ds-dialog', 'Dialog'], ['ds-toast', 'Toast'], ['ds-confirmation', 'Confirmation panel'],
    ['ds-empty', 'Empty state'], ['ds-loading', 'Loading'], ['ds-error', 'Error state'], ['ds-steps', 'Step-by-step form'],
  ] as const;

  readonly citizenBills: PjItem[] = [
    { id: 'a', title: 'November 2026 bill', sub: 'Pay by 13 Dec 2026', value: '₹132.67', tag: 'Due', tone: 'pending' },
    { id: 'b', title: 'October 2026 bill', sub: 'Was due 16 Nov 2026', value: '₹146.00', tag: 'Late', tone: 'problem' },
    { id: 'c', title: 'September 2026 bill', sub: 'Due date 16 Oct 2026', value: '₹130.00', tag: 'Paid', tone: 'done' },
  ];

  /** Compact density applies only on a desktop with a mouse (1024px and wider), as on staff screens. */
  readonly compact = signal(true);

  // ---- fields --------------------------------------------------------------------------------------------------------
  readonly reading = signal('');
  readonly readingDate = signal('');
  readonly readingErrors = signal<PjFormError[]>([]);
  readonly readingError = computed(() => this.readingErrors().find((e) => e.fieldId === 'ds-reading')?.text ?? '');
  readonly dateError = computed(() => this.readingErrors().find((e) => e.fieldId === 'ds-reading-date')?.text ?? '');

  sendReading(): void {
    const errors: PjFormError[] = [];
    const value = this.reading().trim();
    if (!value) errors.push({ fieldId: 'ds-reading', text: 'Enter the meter reading' });
    else if (!/^\d+(\.\d)?$/.test(value)) errors.push({ fieldId: 'ds-reading', text: 'Enter the reading in kilolitres, like 1234.5' });
    if (!this.readingDate()) errors.push({ fieldId: 'ds-reading-date', text: 'Enter the date you read the meter' });
    this.readingErrors.set(errors);
    if (!errors.length) {
      this.toast.show('Reading sent');
      this.reading.set('');
      this.readingDate.set('');
    }
  }

  // ---- choices -------------------------------------------------------------------------------------------------------
  readonly sms = signal(true);
  readonly email = signal(false);

  // ---- register ------------------------------------------------------------------------------------------------------
  private readonly all = sampleProperties();
  readonly listState = signal<ListState>('loaded');
  readonly query = signal('');
  readonly search = signal('');
  readonly lateOnly = signal(false);
  readonly skip = signal(0);
  readonly limit = signal(10);
  readonly loadedAt = signal(new Date());
  readonly picked = signal<SampleProperty | null>(null);
  readonly retriedAt = signal('');

  readonly chips = computed<PjFilterChip[]>(() => (this.lateOnly() ? [{ id: 'late', label: 'Late only' }] : []));
  readonly matching = computed(() => {
    const q = this.search().toLowerCase();
    return this.all.filter((p) => (!this.lateOnly() || p.status === 'Late') &&
      (!q || p.owner.toLowerCase().includes(q) || p.number.toLowerCase().includes(q) || p.address.toLowerCase().includes(q)));
  });
  readonly shown = computed(() => (this.listState() === 'empty' ? [] : this.matching()));
  readonly page = computed(() => this.shown().slice(this.skip(), this.skip() + this.limit()));
  readonly tone = TONE;

  /** What the side panel shows; kept after closing so the panel does not empty while it slides away. */
  readonly panelItem = signal<SampleProperty | null>(null);

  readonly pickedRows = computed<PjSummaryRow[]>(() => {
    const p = this.panelItem();
    if (!p) return [];
    return [
      { label: 'Owner', value: p.owner },
      { label: 'Property number (UPIN)', value: p.number, mono: true },
      { label: 'Ward', value: p.ward },
      { label: 'Amount billed this half-year', value: moneyWhole(p.billed) },
      { label: 'Still due', value: p.due ? moneyExact(p.due) : 'Nothing due' },
    ];
  });

  runSearch(q: string): void {
    this.search.set(q);
    this.skip.set(0);
  }

  toggleLate(): void {
    this.lateOnly.update((v) => !v);
    this.skip.set(0);
  }

  clearSearch(): void {
    this.query.set('');
    this.runSearch('');
    this.lateOnly.set(false);
    if (this.listState() === 'empty') this.listState.set('loaded');
  }

  refresh(): void {
    this.listState.set('loading');
    setTimeout(() => {
      this.listState.set('loaded');
      this.loadedAt.set(new Date());
    }, 900);
  }

  pick(p: SampleProperty): void {
    this.panelItem.set(p);
    this.picked.set(p);
  }

  remind(): void {
    const p = this.panelItem();
    this.picked.set(null);
    if (p) this.toast.show(`Reminder sent to ${p.owner}`, { undo: () => this.toast.show('Reminder withdrawn') });
  }

  readonly undoReminders = () => this.toast.show('Reminders withdrawn');

  retry(): void {
    this.retriedAt.set(timeText(new Date()));
  }

  // ---- summary, figures, progress, tasks ----------------------------------------------------------------------------
  readonly summaryRows: PjSummaryRow[] = [
    { label: 'Owner', value: 'Ravi Kumar', changeId: 'owner' },
    { label: 'Property number (UPIN)', value: 'DEMO-P-0001', mono: true },
    { label: 'Mobile number', value: '98xxxxxx21', changeId: 'mobile' },
    { label: 'Use of the building', value: 'Home' },
  ];
  readonly changed = signal('');

  readonly toCollect = 270345.5;
  readonly money = { short: moneyShort, exact: moneyExact };

  readonly wards = [
    { label: 'Ward 1', value: 0 }, { label: 'Ward 2', value: 38.4 }, { label: 'Ward 3', value: 64.2 },
    { label: 'Ward 4', value: 92 }, { label: 'Ward 5', value: 99.6 },
  ];

  readonly tasks: PjTask[] = [
    { id: 'late', label: 'Late complaints', count: 6 },
    { id: 'owners', label: 'Changes of owner waiting for you', count: 3 },
    { id: 'readings', label: 'Meter readings to check', tag: 'Due today', tone: 'pending' },
  ];
  readonly openedTask = signal('');

  // ---- dialog, loading -----------------------------------------------------------------------------------------------
  readonly asking = signal(false);
  readonly working = signal(false);

  deleteDraft(): void {
    this.asking.set(false);
    this.toast.show('Draft notice deleted');
  }

  // ---- step-by-step form ---------------------------------------------------------------------------------------------
  readonly step = signal(1); // 1-3 questions, 4 check your answers, 5 sent
  readonly stepProperty = signal('');
  readonly stepPipe = signal('');
  readonly stepMobile = signal('');
  readonly stepErrors = signal<PjFormError[]>([]);
  readonly pipes = ['15 mm (most homes)', '20 mm', '25 mm (flats and shops)'];
  readonly stepTitles = ['Which property is the connection for?', 'What size of pipe do you need?', 'How can we contact you?'];

  stepError(id: string): string {
    return this.stepErrors().find((e) => e.fieldId === id)?.text ?? '';
  }

  readonly answers = computed<PjSummaryRow[]>(() => [
    { label: 'Property number', value: this.stepProperty(), mono: true, changeId: '1' },
    { label: 'Pipe size', value: this.stepPipe(), changeId: '2' },
    { label: 'Mobile number', value: this.stepMobile(), changeId: '3' },
  ]);

  /** Where "Continue" goes after a Change link: straight back to the answers. */
  private returnToCheck = false;

  continue(): void {
    const s = this.step();
    const errors: PjFormError[] = [];
    if (s === 1 && !/^[A-Za-z0-9-]{4,}$/.test(this.stepProperty().trim())) {
      errors.push({ fieldId: 'ds-step-property', text: 'Enter the property number, like DEMO-P-0001' });
    }
    if (s === 2 && !this.stepPipe()) errors.push({ fieldId: 'ds-step-pipe-0', text: 'Choose a pipe size' });
    if (s === 3 && !/^[6-9]\d{9}$/.test(this.stepMobile().trim())) {
      errors.push({ fieldId: 'ds-step-mobile', text: 'Enter a 10-digit mobile number, like 9876543210' });
    }
    this.stepErrors.set(errors);
    if (errors.length) return;
    this.step.set(this.returnToCheck ? 4 : s + 1);
    this.returnToCheck = false;
  }

  back(): void {
    this.stepErrors.set([]);
    this.returnToCheck = false;
    this.step.update((s) => Math.max(1, s - 1));
  }

  changeAnswer(id: string): void {
    this.returnToCheck = true;
    this.stepErrors.set([]);
    this.step.set(Number(id));
  }

  startAgain(): void {
    this.stepProperty.set('');
    this.stepPipe.set('');
    this.stepMobile.set('');
    this.stepErrors.set([]);
    this.step.set(1);
  }

  jump(id: string): void {
    const el = document.getElementById(id);
    if (!el) return;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    el.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
    el.focus({ preventScroll: true });
  }
}
