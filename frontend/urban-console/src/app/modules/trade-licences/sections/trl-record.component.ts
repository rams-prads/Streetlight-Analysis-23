import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TrlAccess, TrlEvent, TrlRecord, TrlYear } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyWhole } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { ErrorStateComponent, PjSummaryRow, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { TrlSumComponent } from '../shared/trl-sum.component';
import { TrlPlaceCardComponent } from '../shared/trl-place-card.component';
import { TrlPlaceInComponent } from '../shared/trl-place-in.component';
import { rupees } from '../shared/trl-total.component';
import { TrlCertificatePanelComponent } from '../dialogs/certificate-panel/trl-certificate-panel.component';
import { TrlCounterRenewComponent } from '../dialogs/counter-renew/trl-counter-renew.component';
import { TrlShowCauseComponent } from '../dialogs/show-cause/trl-show-cause.component';
import { TrlCasePanelComponent } from '../dialogs/case-panel/trl-case-panel.component';
import { PAY_MODE, RISK_TEXT, decideText, errorText, outcomeText, statusOf, yearTone } from '../trl-utils';

const WATER_STATUS: Record<string, string> = { ACTIVE: 'in use', TEMP_DISCONNECTED: 'cut off for now', DISCONNECTED: 'cut off', CLOSED: 'closed' };

/** One trade's record (TRL-T18): the licence it holds now, how its fee is worked out, every year it renewed, and what the city knows of the place. */
@Component({
  selector: 'app-trl-record',
  standalone: true,
  imports: [RouterLink, IconComponent, ErrorStateComponent, SkeletonComponent, SummaryListComponent, TagComponent, TrlSumComponent, TrlPlaceCardComponent, TrlPlaceInComponent, TrlCertificatePanelComponent,
    TrlCounterRenewComponent, TrlShowCauseComponent, TrlCasePanelComponent],
  templateUrl: './trl-record.component.html',
})
export class TrlRecordComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly licenceNo = input.required<string>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);

  readonly record = signal<TrlRecord | null>(null);
  readonly failed = signal('');
  readonly missing = signal(false);
  readonly picked = signal<TrlYear | null>(null);
  readonly certOpen = signal(false);
  readonly renewOpen = signal(false);
  readonly causeOpen = signal(false);
  /** The case open in the side panel. */
  readonly caseOpen = signal('');
  readonly money = moneyWhole;
  readonly rupees = rupees;
  readonly date = dateText;
  readonly outcomeText = outcomeText;
  readonly yearTone = yearTone;

  readonly status = computed(() => {
    const r = this.record();
    return r ? statusOf({ status: r.status, validTo: r.validTo, owes: r.owes?.total ?? null, thisYear: r.years[0]?.year === this.access().licenceYear ? r.years[0] : null }) : null;
  });

  /** This year's row, when the trade has renewed. */
  readonly thisYear = computed(() => {
    const r = this.record();
    return r?.years.find((y) => y.year === this.access().licenceYear && y.outcome !== 'NOT_RENEWED') ?? null;
  });

  /** Oldest year first, the way the strip reads left to right. */
  readonly strip = computed(() => [...(this.record()?.years ?? [])].reverse());

  private can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  /** The licensing counter takes a renewal fee from a trade that has not renewed. */
  readonly canRenew = computed(() => this.record()?.status === 'NOT_RENEWED' && !!this.record()?.owes && this.can('counter.collect'));
  /** A show-cause notice is raised against a licence in force with no case already open. */
  readonly canRaise = computed(() => this.record()?.status === 'IN_FORCE' && !this.record()?.openCase && this.can('cases.raise'));
  /** The suspension decided at the last hearing, while it runs. */
  readonly suspension = computed(() => {
    const r = this.record();
    return r?.status === 'SUSPENDED' ? (r.events.find((e) => e.type === 'CASE' && e.decision === 'SUSPEND') ?? null) : null;
  });

  readonly late = computed(() => this.record()?.years.filter((y) => y.outcome === 'LATE').length ?? 0);
  readonly missed = computed(() => this.record()?.years.filter((y) => y.outcome === 'NOT_RENEWED').length ?? 0);

  /** The strip in one sentence. */
  readonly stripText = computed(() => {
    const r = this.record();
    if (!r) return '';
    const n = r.years.length;
    const bits = [`Licensed since ${r.firstYearLabel}, ${n} ${n === 1 ? 'year' : 'years'}`];
    if (!this.late() && !this.missed()) bits.push('renewed on time every year');
    else {
      if (this.late()) bits.push(`renewed late ${this.late() === 1 ? 'once' : `${this.late()} times`}`);
      if (this.missed()) bits.push(`did not renew ${this.missed() === 1 ? 'once' : `${this.missed()} times`}`);
    }
    return bits.join(', ') + '.';
  });

  readonly details = computed<PjSummaryRow[]>(() => {
    const r = this.record();
    if (!r) return [];
    const where = [r.doorNo, r.roadName, r.ward ? `Ward ${r.ward.number}, ${r.ward.name}` : ''].filter(Boolean).join(', ');
    const rows: PjSummaryRow[] = [
      { label: 'Owner', value: r.owner },
      { label: 'Mobile', value: r.ownerMobile || '' },
      { label: 'Address', value: where },
      { label: 'Trade', value: r.category.name },
      { label: 'Fee class', value: r.tradeClass ? `${r.tradeClass.code}, ${r.tradeClass.name}` : '' },
      { label: 'How it is decided', value: `${decideText(r.category)}; ${RISK_TEXT[r.category.risk].toLowerCase()}` },
    ];
    const basis = r.tradeClass?.basis;
    if (basis === 'PER_UNIT') rows.push({ label: 'Licensed for', value: `${r.units} ${r.tradeClass?.unit || 'unit'}${r.units === 1 ? '' : 's'}` });
    else rows.push({ label: 'Area of the premises', value: `${r.areaSqft.toLocaleString('en-IN')} sq ft` });
    if (basis === 'AREA_ROAD') rows.push({ label: 'Road in front', value: `${r.roadWidthFt} ft wide` });
    rows.push({ label: 'Small or micro unit (MSME)', value: r.isMsme ? 'Yes' : 'No' });
    if (r.enterprise) {
      const e = r.enterprise;
      rows.push({ label: 'Enterprise', value: [e.kindName, e.scaleName?.toLowerCase()].filter(Boolean).join(', ') });
      if (e.number) rows.push({ label: `${e.register} number`, value: `${e.number}. ${e.checkText}` });
      if (e.noVisitsUntil) rows.push({ label: 'No routine visits until', value: dateText(e.noVisitsUntil) });
    }
    if (r.business) rows.push({ label: 'Kind of business', value: r.business.name + (r.business.pan ? `, PAN ${r.business.pan}` : '') });
    if (r.nextInspection) rows.push({ label: 'Next inspection', value: `${dateText(r.nextInspection.dueOn)}, ${r.nextInspection.inspector}` });
    if (r.closedOn) rows.push({ label: 'Closed on', value: dateText(r.closedOn) });
    return rows;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.missing.set(false);
    this.trl.get<TrlRecord>(`/establishments/${encodeURIComponent(this.licenceNo())}`).subscribe({
      next: (r) => this.record.set(r),
      error: (e) => (e?.status === 404 ? this.missing.set(true) : this.failed.set(errorText(e))),
    });
  }

  payText(y: TrlYear): string {
    const how = y.payMode ? PAY_MODE[y.payMode] || '' : '';
    const paid = [`Paid ${moneyWhole(y.paid)}`, how, y.paidOn ? `on ${dateText(y.paidOn)}` : ''].filter(Boolean).join(' ');
    return y.lateFee ? `${paid}: ${moneyWhole(y.fee)} fee and ${moneyWhole(y.lateFee)} late fee.` : `${paid}.`;
  }

  /** A strip cell's words, read aloud and shown on hover. */
  cellText(y: TrlYear): string {
    return `${y.label}: ${outcomeText(y)}${y.paid ? `, paid ${moneyWhole(y.paid)}` : ''}`;
  }

  /** "Commercial, in use". */
  waterText(w: { category: string; status: string }): string {
    const kind = w.category ? w.category.charAt(0) + w.category.slice(1).toLowerCase().replace(/_/g, ' ') : 'Connection';
    return `${kind}, ${WATER_STATUS[w.status] ?? w.status.toLowerCase().replace(/_/g, ' ')}`;
  }

  /** A case opens in the side panel; anything else is a line of history. */
  openEvent(e: TrlEvent): void {
    if (e.type === 'CASE' && this.can('cases.view')) this.caseOpen.set(e.ref);
  }

  pick(y: TrlYear): void {
    this.picked.set(this.picked()?.year === y.year ? null : y);
  }
}
