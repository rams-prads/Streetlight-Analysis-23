import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvQuality, GrvScore } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { plural } from '../grv-utils';

type By = 'officer' | 'ward' | 'category';

/**
 * Quality scores (SRS GRV-FR-019): closed complaints checked again at random, scored by officer, ward and kind of complaint, with
 * how often each one's work came back (GRV-FR-018). What needs looking at comes first: flagged, then the lowest score.
 */
@Component({
  selector: 'app-grv-quality',
  standalone: true,
  imports: [...PJ_UI],
  templateUrl: './grv-quality.component.html',
})
export class GrvQualityComponent implements OnInit {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly plural = plural;

  readonly tabs: { by: By; en: string; te: string; column: string; one: string; many: string }[] = [
    { by: 'officer', en: 'By officer', te: 'అధికారి వారీగా', column: 'Officer', one: 'officer', many: 'officers' },
    { by: 'ward', en: 'By ward', te: 'వార్డు వారీగా', column: 'Ward', one: 'ward', many: 'wards' },
    { by: 'category', en: 'By kind of complaint', te: 'ఫిర్యాదు రకం వారీగా', column: 'Kind of complaint', one: 'kind of complaint', many: 'kinds of complaint' },
  ];
  readonly periods = [30, 90, 365];
  readonly by = signal<By>('officer');
  readonly days = signal(90);
  readonly tab = computed(() => this.tabs.find((t) => t.by === this.by())!);
  readonly summary = signal<GrvQuality | null>(null);
  readonly summaryFailed = signal(false);

  readonly list = new PtxRegister<GrvScore>((q) => this.grv.get<Page<GrvScore>>('/quality/scores', { ...q, by: this.by(), days: this.days() }), {});

  /** The latest sample in one sentence. */
  readonly answer = computed(() => {
    const d = this.summary()?.latest;
    if (!d) return 'No sample has been drawn yet. The first is drawn at the start of next month.';
    const month = new Date(`${d.month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
    if (!d.picked) return `No complaints closed in ${month} were left to check.`;
    return `${d.picked} of the ${plural(d.population, 'complaint')} closed in ${month} were picked at random; ${d.checked} checked so far.`;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loadSummary();
    this.list.reload();
  }

  loadSummary(): void {
    this.summaryFailed.set(false);
    this.grv.get<GrvQuality>('/quality/summary', { days: this.days() }).subscribe({
      next: (s) => this.summary.set(s),
      error: () => this.summaryFailed.set(true),
    });
  }

  setBy(by: By): void {
    this.by.set(by);
    this.list.search.set('');
    this.list.reload();
  }

  setDays(days: number): void {
    this.days.set(days);
    this.load();
  }

  pct(v: number | null): string {
    return v === null ? '–' : `${v}%`;
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }
}
