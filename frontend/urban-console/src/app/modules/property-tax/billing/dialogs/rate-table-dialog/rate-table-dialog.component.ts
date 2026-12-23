import { Component, EventEmitter, Input, OnInit, Output, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { PtxAccess, RateTable } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../../../core/services/dialog.service';
import { errorText, todayIso } from '../../../ptx-utils';
import { LOCATION_METHODS, RATE_METHODS, RateMethod, methodOf } from '../../rate-methods';

/**
 * Proposes a new rate table version, starting from a copy of the one in force (PT-10). It takes effect only after the
 * Commissioner approves it, and never from a past date.
 */
@Component({
  selector: 'app-rate-table-dialog',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './rate-table-dialog.component.html',
})
export class RateTableDialogComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  @Input({ required: true }) base!: RateTable;
  @Output() closed = new EventEmitter<boolean>();
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  i18n = inject(PtxI18nService);

  rules: any = {};
  zones: string[] = [];
  effectiveFrom = '';
  orderReference = '';
  reason = '';
  busy = signal(false);
  readonly today = todayIso();
  readonly methods = (Object.keys(RATE_METHODS) as RateMethod[]).map((value) => ({ value, label: RATE_METHODS[value].label }));
  readonly locations = LOCATION_METHODS;
  /** Rooftop installations pay a fixed yearly tax each, instead of by area. */
  roofFixed = false;

  spec() {
    return methodOf(this.rules);
  }

  /** Another way of valuing needs its own values: the tables open blank, and what was typed for the other way is kept until sending. */
  pickMethod(method: RateMethod): void {
    this.rules.method = method;
    const { values, rates } = this.spec();
    this.rules[rates] ??= Object.fromEntries(this.usages().map((u) => [u.code, null]));
    this.rules[values] ??= Object.fromEntries(this.zones.map((z) => [z, Object.fromEntries(this.usages().map((u) => [u.code,
      Object.fromEntries(this.constructions().map((c) => [c.code, null]))]))]));
    if (method === 'CAPITAL_VALUE') this.roofFixed = true;
  }

  bandFrom(i: number): number {
    return i ? this.rules.roadWidthBands[i - 1].toFt || 0 : 0;
  }

  addWidth(): void {
    const bands = this.rules.roadWidthBands;
    const last = bands[bands.length - 1];
    if (last) last.toFt = this.bandFrom(bands.length - 1) + 10;
    bands.push({ toFt: null, percent: last?.percent ?? 100 });
  }

  removeWidth(i: number): void {
    this.rules.roadWidthBands.splice(i, 1);
    this.rules.roadWidthBands[this.rules.roadWidthBands.length - 1].toFt = null;
  }

  /** Values still blank, in words; '' when the table is complete. */
  private gaps(rules: any): string {
    const { values, rates } = this.spec();
    const blank = (v: any) => typeof v !== 'number';
    if (this.usages().some((u) => blank(rules[rates]?.[u.code]))) return 'Enter the tax percent for every use.';
    const zone = this.zones.find((z) => this.usages().some((u) => this.constructions().some((c) => blank(rules[values]?.[z]?.[u.code]?.[c.code]))));
    if (zone) return `Zone ${zone} has values still to fill in.`;
    if (this.roofFixed && (this.access.codes.ROOFTOP_TYPE || []).some((c) => blank(rules.rooftopInstallations[c.code].annualTaxPerInstallation))) return 'Enter the yearly tax for every kind of rooftop installation.';
    if (rules.locationMethod === 'ROAD_WIDTH' && rules.roadWidthBands.some((b: any, i: number, all: any[]) => i < all.length - 1 && !(b.toFt > b.fromFt))) return 'Each road width must end after it starts.';
    return '';
  }

  ngOnInit(): void {
    this.rules = JSON.parse(JSON.stringify(this.base.rules));
    this.rules.rateZones.byWardNumber = this.rules.rateZones.byWardNumber || {};
    this.access.wards.forEach((w) => {
      if (!this.rules.rateZones.byWardNumber[w.wardNumber]) this.rules.rateZones.byWardNumber[w.wardNumber] = this.rules.rateZones.default;
    });
    this.rules.method ??= 'ARV';
    this.zones = Object.keys(this.rules[this.spec().values] || {});
    // rules added later are filled in with neutral values so older tables can be copied and extended
    this.rules.roadClassFactorPercent = this.rules.roadClassFactorPercent || {};
    (this.access.codes.ROAD_CLASS || []).forEach((c) => (this.rules.roadClassFactorPercent[c.code] ??= 100));
    this.rules.rooftopInstallations = this.rules.rooftopInstallations || {};
    (this.access.codes.ROOFTOP_TYPE || []).forEach((c) => (this.rules.rooftopInstallations[c.code] ??= { labelEn: c.nameEn, monthlyRatePerSqft: 0, usageCode: 'COMMERCIAL' }));
    this.rules.accommodation = this.rules.accommodation || { usageCode: 'COMMERCIAL', rateFactorPercent: 100 };
    this.rules.setbackPenalty = this.rules.setbackPenalty || { toleranceFt: 0, percentOfTax: 0 };
    this.rules.locationMethod ??= 'ROAD_CLASS';
    this.rules.cornerPlotFactorPercent ??= 100;
    this.rules.roadWidthBands = this.rules.roadWidthBands?.length ? this.rules.roadWidthBands : [{ toFt: null, percent: 100 }];
    this.rules.revisionLimits = { maxIncreasePercent: null, maxDecreasePercent: null, ...this.rules.revisionLimits };
    this.roofFixed = Object.values<any>(this.rules.rooftopInstallations).some((r) => r.annualTaxPerInstallation !== undefined);
    const d = new Date();
    const nextFy = new Date(d.getMonth() >= 3 ? d.getFullYear() + 1 : d.getFullYear(), 3, 1);
    this.effectiveFrom = `${nextFy.getFullYear()}-04-01`;
  }

  usages() {
    return this.access.codes.USAGE || [];
  }

  constructions() {
    return this.access.codes.CONSTRUCTION || [];
  }

  addBand(): void {
    const bands = this.rules.depreciation;
    const last = bands[bands.length - 1];
    const from = last ? (last.toAge ?? last.fromAge) + 1 : 0;
    if (last && last.toAge === null) last.toAge = from - 1;
    bands.push({ fromAge: from, toAge: null, percent: 0 });
  }

  /** Numbers typed into inputs arrive as strings: turn them back into numbers before sending. */
  private numeric(value: any): any {
    if (Array.isArray(value)) return value.map((v) => this.numeric(v));
    if (value && typeof value === 'object') {
      const out: any = {};
      Object.keys(value).forEach((k) => (out[k] = this.numeric(value[k])));
      return out;
    }
    if (typeof value === 'string' && value.trim() !== '' && !isNaN(Number(value))) return Number(value);
    return value;
  }

  submit(): void {
    const rules = this.numeric(this.rules);
    // zone letters and codes stay text
    rules.rateZones.default = String(this.rules.rateZones.default);
    Object.keys(rules.rateZones.byWardNumber).forEach((k) => (rules.rateZones.byWardNumber[k] = String(this.rules.rateZones.byWardNumber[k])));
    Object.keys(rules.rooftopInstallations || {}).forEach((k) => {
      rules.rooftopInstallations[k].labelEn = String(this.rules.rooftopInstallations[k].labelEn);
      rules.rooftopInstallations[k].usageCode = String(this.rules.rooftopInstallations[k].usageCode);
    });
    rules.accommodation.usageCode = String(this.rules.accommodation.usageCode);
    (rules.cess || []).forEach((c: any, i: number) => {
      c.code = String(this.rules.cess[i].code);
      c.labelEn = String(this.rules.cess[i].labelEn);
      c.labelTe = String(this.rules.cess[i].labelTe ?? '');
    });
    rules.depreciation.forEach((b: any) => {
      if (b.toAge === '' || b.toAge === undefined) b.toAge = null;
    });
    rules.roadWidthBands.forEach((b: any, i: number, all: any[]) => (b.fromFt = i ? all[i - 1].toFt : 0));
    const gap = this.gaps(rules);
    if (gap) {
      this.dialog.showToast(gap, 'warning');
      return;
    }
    // only what the chosen way of valuing uses is sent
    const { values, rates } = this.spec();
    Object.values(RATE_METHODS).forEach((m) => {
      if (m.values !== values) delete rules[m.values];
      if (m.rates !== rates) delete rules[m.rates];
    });
    if (rules.locationMethod !== 'ROAD_WIDTH') delete rules.roadWidthBands;
    Object.values<any>(rules.rooftopInstallations).forEach((r) => delete r[this.roofFixed ? 'monthlyRatePerSqft' : 'annualTaxPerInstallation']);
    Object.keys(rules.revisionLimits).forEach((k) => typeof rules.revisionLimits[k] !== 'number' && delete rules.revisionLimits[k]);
    this.busy.set(true);
    this.ptx.post('/rate-tables', { effectiveFrom: this.effectiveFrom, rules, orderReference: this.orderReference || null, reason: this.reason }).subscribe({
      next: (t) => {
        this.busy.set(false);
        this.dialog.showToast(`Rate table v${t.version} proposed. It waits for the Commissioner's approval under Approvals.`, 'success');
        this.closed.emit(true);
      },
      error: (e) => {
        this.busy.set(false);
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }
}
