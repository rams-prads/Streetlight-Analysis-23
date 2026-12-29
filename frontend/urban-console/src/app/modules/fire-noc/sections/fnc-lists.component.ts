import { Component, computed, inject, input, output } from '@angular/core';
import { FncService } from '../../../core/services/fnc.service';
import { dateText, moneyExact, plural } from '../../../shared/format/pj-format';
import { RegisterAction, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { PjTone } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { FncAudit, FncAuditor, FncBuildingRow, FncCase, FncFinding, FncFire, FncHydrant, FncStation, FncTrade, TRADE, WATER, auditTag, buildingTag, caseTag, findingTag, foundBy } from '../fnc-safety';
import { auditReportAsk, auditorAsk, buildingAsk, causeAsk, decideAuditAsk, fireAsk, fixedAsk, hydrantAsk, stationAsk, tieAsk } from '../fnc-steps';
import { FncSetup, GRADES, dateTimeText, gradeText } from '../fnc-utils';

const grades = { key: 'grade', label: 'Fire risk', options: GRADES.map((g) => ({ value: g, text: gradeText(g) })) };
const bars = (n: number | null) => (n == null ? '–' : `${n} bar`);

/** The registers of the fire cell: every building, what is missing, audits, action, fires, trades that need a NOC, and where help and water come from. */
@Component({
  selector: 'app-fnc-lists',
  standalone: true,
  imports: [UchCityMapComponent, WorkRegisterComponent],
  template: `
    @switch (page()) {
      @case ('buildings') { <pj-work-register [spec]="buildings()" [api]="fnc" [mapView]="map" /> }
      @case ('measures') { <pj-work-register [spec]="measures" [api]="fnc" /> }
      @case ('audits') { <pj-work-register [spec]="audits" [api]="fnc" /> }
      @case ('auditors') { <pj-work-register [spec]="auditors" [api]="fnc" /> }
      @case ('unsafe') { <pj-work-register [spec]="unsafe" [api]="fnc" [mapView]="map" /> }
      @case ('fires') { <pj-work-register [spec]="fires()" [api]="fnc" [mapView]="map" /> }
      @case ('trades') { <pj-work-register [spec]="trades" [api]="fnc" /> }
      @case ('stations') { <pj-work-register [spec]="stations" [api]="fnc" [mapView]="map" /> }
      @case ('hydrants') { <pj-work-register [spec]="hydrants" [api]="fnc" [mapView]="map" /> }
    }
    <ng-template #map let-rows><app-uch-city-map [marks]="marks(rows)" label="Map of these places" height="min(66vh, 600px)" (go)="goTo($event)" /></ng-template>
  `,
  styles: `:host { display: block; min-width: 0; }`,
})
export class FncListsComponent {
  readonly page = input.required<string>();
  readonly setup = input<FncSetup | null>(null);
  readonly navigate = output<string>();
  readonly fnc = inject(FncService);
  private toBuilding = (no: string | null) => { if (no) this.navigate.emit('building/' + no); };
  private see = (r: { buildingNo: string | null }): RegisterAction<any>[] => (r.buildingNo ? [{ text: 'Open the building', run: () => this.toBuilding(r.buildingNo) }] : []);

  readonly buildings = computed<RegisterSpec<FncBuildingRow>>(() => ({
    path: '/buildings', label: 'Buildings', one: 'building', many: 'buildings', placeholder: 'Building, address, owner or number', icon: 'ri-building-2-line', emptyHeading: 'No building here', emptyText: 'A building comes on the register with its Fire NOC, or when it is added here.',
    id: (b) => b.buildingNo, title: (b) => b.name, tag: buildingTag, stateHead: 'Fire NOC', opens: (b) => this.toBuilding(b.buildingNo), groupKey: 'view',
    groups: [{ value: '', text: 'All', count: (p) => p.counts?.ALL }, { value: 'NO_NOC', text: 'No NOC in force', count: (p) => p.counts?.NO_NOC }, { value: 'MISSING', text: 'Measures missing', count: (p) => p.counts?.MISSING }, { value: 'AUDIT', text: 'Audit due', count: (p) => p.counts?.AUDIT }, { value: 'UNSAFE', text: 'Action taken', count: (p) => p.counts?.UNSAFE }],
    filters: [grades, { key: 'occupancy', label: 'Used as', options: (this.setup()?.occupancies || []).filter((o) => o.code !== 'EVENT').map((o) => ({ value: o.code, text: o.en })) }],
    columns: [{ head: 'Building', text: (b) => b.name, note: (b) => b.address, noteHead: 'Address' }, { head: 'Used as', text: (b) => b.occupancyEn, note: (b) => `${b.heightM} m, up to ${b.occupants.toLocaleString('en-IN')} people`, noteHead: 'Size', from: 'lg' }, { head: 'Risk', text: (b) => gradeText(b.grade), note: (b) => `${b.score} points`, noteHead: 'Points' },
      { head: 'Missing', text: (b) => (b.openFindings ? String(b.openFindings) : '–'), note: (b) => (b.lateFindings ? `${b.lateFindings} late` : ''), noteHead: 'Late', num: true }, { head: 'Next visit', text: (b) => dateText(b.visitDue), note: (b) => (b.visitLate ? 'Late' : ''), from: 'md' }],
    facts: () => [], add: [{ text: 'Add a building', ask: () => buildingAsk(this.setup()) }], exports: true,
  }));

  readonly measures: RegisterSpec<FncFinding> = {
    path: '/findings', label: 'Missing safety measures', one: 'measure', many: 'measures', placeholder: 'Measure, building or number', icon: 'ri-tools-line', emptyHeading: 'Nothing is missing here', emptyText: 'What an inspection or an audit finds missing is listed here until it is put right.',
    id: (f) => f.id, title: (f) => f.en, tag: findingTag, groupKey: 'view',
    groups: [{ value: '', text: 'All open' }, { value: 'LATE', text: 'Late', count: (p) => p.counts?.LATE }, { value: 'OPEN', text: 'With the owner', count: (p) => p.counts?.OPEN }, { value: 'FIXED', text: 'Said to be put right', count: (p) => p.counts?.FIXED }, { value: 'CLOSED', text: 'Put right', count: (p) => p.counts?.CLOSED }],
    filters: [{ key: 'source', label: 'Found by', options: [{ value: 'APPLICATION', text: 'NOC inspection' }, { value: 'VISIT', text: 'Visit' }, { value: 'AUDIT', text: 'Audit' }] }],
    columns: [{ head: 'What is missing', text: (f) => f.en, note: (f) => f.note || '', noteHead: 'Note' }, { head: 'Building', text: (f) => f.name || '', note: (f) => f.address || '', noteHead: 'Address' }, { head: 'Found', text: (f) => dateText(f.foundOn), from: 'md' }, { head: 'Put right by', text: (f) => dateText(f.dueOn) }],
    facts: (f) => [...fact('Building', f.name), ...fact('Address', f.address), ...fact('What is wrong', f.note), ...fact('Found on', `${dateText(f.foundOn)}, by ${foundBy(f.source)}`), ...fact('Put right by', dateText(f.dueOn)), ...fact('What the owner did', f.fixedNote), ...fact('Said by', f.fixedBy ? `${f.fixedBy}, ${dateText(f.fixedAt)}` : ''), ...fact('Checked by', f.closedBy ? `${f.closedBy}, ${dateText(f.closedAt)}` : '')],
    actions: (f) => [...(f.state === 'OPEN' ? [{ text: 'Record that it is put right', ask: fixedAsk }] : []), ...this.see(f)], exports: true,
  };

  readonly audits: RegisterSpec<FncAudit> = {
    path: '/audits', label: 'Fire audits', one: 'audit', many: 'audits', placeholder: 'Building, auditor or number', icon: 'ri-file-search-line', emptyHeading: 'No audit here', emptyText: 'Ask for an audit from the page of a building.',
    id: (a) => a.auditNo, title: (a) => a.name || a.auditNo, tag: auditTag, groupKey: 'view',
    groups: [{ value: '', text: 'All', count: (p) => p.counts?.ALL }, { value: 'WAITING', text: 'With the auditor', count: (p) => p.counts?.WAITING }, { value: 'LATE', text: 'Late', count: (p) => p.counts?.LATE }, { value: 'LOOK', text: 'To check', count: (p) => p.counts?.LOOK }, { value: 'DONE', text: 'Done', count: (p) => p.counts?.DONE }],
    columns: [{ head: 'Building', text: (a) => a.name || '', note: (a) => a.address || '', noteHead: 'Address' }, { head: 'Auditor', text: (a) => a.auditor, note: (a) => a.licenceNo, noteHead: 'Licence' }, { head: 'Asked for', text: (a) => dateText(a.askedAt), from: 'md' }, { head: 'Report by', text: (a) => dateText(a.dueOn) }, { head: 'Missing', text: (a) => (a.visitedOn ? String(a.found.length) : '–'), num: true, from: 'md' }],
    facts: (a) => [...fact('Address', a.address), ...fact('Auditor', a.auditor), ...fact('Licence', a.licenceNo, true), ...fact('Asked for', dateText(a.askedAt)), ...fact('Report by', dateText(a.dueOn)), ...fact('To look at closely', a.why), ...fact('Audited on', a.visitedOn ? dateText(a.visitedOn) : ''), ...fact('What the auditor says', a.summary),
      ...fact('Not in place', a.found.map((f) => f.en + (f.note ? ` (${f.note})` : '')).join(', ')), ...fact('Decided by', a.decidedBy ? `${a.decidedBy}, ${dateText(a.decidedAt)}` : ''), ...fact('Note', a.decisionNote)],
    actions: (a) => [...(a.state === 'ASKED' || a.state === 'RETURNED' ? [{ text: 'Record the report', ask: () => auditReportAsk(a, this.setup()) }] : []), ...(a.state === 'REPORTED' ? [{ text: 'Accept it', ask: () => decideAuditAsk(a, true) }, { text: 'Send it back', ask: () => decideAuditAsk(a, false) }] : []), ...this.see(a)], exports: true,
  };

  readonly auditors: RegisterSpec<FncAuditor> = {
    path: '/auditors', label: 'Fire auditors', one: 'auditor', many: 'auditors', placeholder: 'Firm, person or licence', icon: 'ri-user-star-line', emptyHeading: 'No auditor here', emptyText: 'Add the firms the city allows to audit buildings.',
    id: (a) => a.licenceNo, title: (a) => a.name, tag: (a) => (a.ended ? { text: 'Licence ended', tone: 'problem' } : a.usable ? { text: 'Can be given audits', tone: 'done' } : { text: 'Not in use', tone: 'neutral' }),
    columns: [{ head: 'Firm', text: (a) => a.name, note: (a) => a.licenceNo, noteHead: 'Licence' }, { head: 'Signs', text: (a) => a.person }, { head: 'Mobile', text: (a) => a.mobile || '', from: 'md' }, { head: 'Licence until', text: (a) => dateText(a.validTo) }],
    facts: (a) => [...fact('Licence', a.licenceNo, true), ...fact('Runs until', dateText(a.validTo)), ...fact('Person who signs', a.person), ...fact('Mobile', a.mobile), ...fact('Note', a.note)], actions: () => [{ text: 'Change', ask: (a) => auditorAsk(a) }], add: [{ text: 'Add an auditor', ask: () => auditorAsk() }],
  };

  readonly unsafe: RegisterSpec<FncCase> = {
    path: '/cases', label: 'Action on unsafe buildings', one: 'case', many: 'cases', placeholder: 'Building, owner or case number', icon: 'ri-alarm-warning-line', emptyHeading: 'No action here', emptyText: 'Start action from the page of a building that is not safe.',
    id: (c) => c.caseNo, title: (c) => c.name, tag: caseTag, opens: (c) => this.toBuilding(c.buildingNo),
    groups: [{ value: '', text: 'Open', count: (p) => p.counts?.OPEN }, { value: 'NOTICE', text: 'Notice stage', count: (p) => p.counts?.NOTICE }, { value: 'ORDERED', text: 'To seal', count: (p) => p.counts?.ORDERED }, { value: 'SEALED', text: 'Sealed', count: (p) => p.counts?.SEALED }, { value: 'CLOSED', text: 'Closed', count: (p) => p.counts?.CLOSED }],
    columns: [{ head: 'Building', text: (c) => c.name, note: (c) => c.address, noteHead: 'Address' }, { head: 'Why', text: (c) => c.groundEn, note: (c) => (c.danger ? 'People in danger' : ''), noteHead: 'Danger', from: 'md' }, { head: 'What comes next', text: (c) => c.next.en || '–', note: (c) => (c.next.locked ? `Opens ${dateText(c.next.opensOn!)}` : c.needsChief ? 'By the Commissioner' : ''), noteHead: 'When' }, { head: 'Open for', text: (c) => (c.state === 'CLOSED' ? '–' : plural(c.days, 'day')), num: true, from: 'md' }],
    facts: () => [], exports: true,
  };

  readonly fires = computed<RegisterSpec<FncFire>>(() => ({
    path: '/fires', label: 'Fires', one: 'fire', many: 'fires', placeholder: 'Building, place or number', icon: 'ri-fire-line', emptyHeading: 'No fire here', emptyText: 'Record each fire the stations go to. The building is looked at again within 7 days.',
    id: (f) => f.fireNo, title: (f) => f.name || f.place, groupKey: 'view', tag: (f) => (!f.buildingNo ? { text: 'No building tied', tone: 'neutral' } : f.reviewText ? { text: 'Looked at', tone: 'done' } : f.reviewLate ? { text: 'Visit late', tone: 'problem' } : { text: 'Visit planned', tone: 'pending' }),
    groups: [{ value: '', text: 'All', count: (p) => p.counts?.ALL }, { value: 'REVIEW', text: 'Building to look at', count: (p) => p.counts?.REVIEW }, { value: 'NO_BUILDING', text: 'No building tied', count: (p) => p.counts?.NO_BUILDING }, { value: 'DONE', text: 'Looked at', count: (p) => p.counts?.DONE }],
    filters: [{ key: 'cause', label: 'Cause', options: (this.setup()?.causes || []).map((c) => ({ value: c.code, text: c.en })) }],
    columns: [{ head: 'Where', text: (f) => f.name || f.place, note: (f) => (f.name ? f.place : f.fireNo) }, { head: 'When', text: (f) => dateTimeText(f.at) }, { head: 'Cause', text: (f) => f.causeEn, from: 'md' }, { head: 'Reached in', text: (f) => (f.minutesToReach == null ? '–' : `${f.minutesToReach} min`), num: true, from: 'md' }, { head: 'Fire NOC that day', text: (f) => f.nocThenEn || '–', from: 'lg' }],
    facts: (f) => [...fact('Place', f.place), ...fact('Call came at', dateTimeText(f.at)), ...fact('Reached at', f.reachedAt ? `${dateTimeText(f.reachedAt)}, in ${f.minutesToReach} minutes` : ''), ...fact('Out at', f.outAt ? dateTimeText(f.outAt) : ''), ...fact('Station', f.station), ...fact('Engines', f.engines), ...fact('Cause', f.causeEn), ...fact('What happened', f.text),
      ...fact('People', f.hurt || f.died ? `${f.hurt} hurt, ${f.died} died` : 'Nobody was hurt'), ...fact('Loss, about', f.loss == null ? '' : moneyExact(f.loss)), ...fact('Fire NOC on that day', f.nocThenEn), ...fact('To be looked at by', !f.reviewText && f.reviewDue ? dateText(f.reviewDue) : ''), ...fact('What the visit found', f.reviewText), ...fact('Looked at by', f.reviewedBy ? `${f.reviewedBy}, ${dateText(f.reviewedAt)}` : '')],
    actions: (f) => [...(!f.buildingNo && f.latitude != null ? [{ text: 'Tie it to a building', ask: () => tieAsk(f, this.fnc) }] : []), { text: 'Cause and loss', ask: () => causeAsk(f, this.setup()) }, ...this.see(f)], add: [{ text: 'Record a fire', ask: () => fireAsk(this.setup(), this.fnc) }], exports: true,
  }));

  readonly trades: RegisterSpec<FncTrade> = {
    path: '/trades', label: 'Trades that need a Fire NOC', one: 'trade', many: 'trades', placeholder: 'Trade, owner, address or licence', icon: 'ri-store-2-line', emptyHeading: 'No trade here', emptyText: 'Licensed trades of the kinds that need a Fire NOC are listed here from Trade Licences.',
    id: (t) => t.licenceNo, title: (t) => t.name, tag: (t) => TRADE[t.state], stateHead: 'Fire NOC', groupKey: 'view',
    groups: [{ value: '', text: 'All', count: (p) => p.counts?.ALL }, { value: 'NONE', text: 'No NOC given', count: (p) => p.counts?.NONE }, { value: 'UNKNOWN', text: 'Number not found', count: (p) => p.counts?.UNKNOWN }, { value: 'ENDED', text: 'NOC ended', count: (p) => p.counts?.ENDED }, { value: 'VALID', text: 'NOC in force', count: (p) => p.counts?.VALID }],
    columns: [{ head: 'Trade', text: (t) => t.name, note: (t) => t.licenceNo, noteHead: 'Licence' }, { head: 'Kind', text: (t) => t.category }, { head: 'Address', text: (t) => t.address, from: 'md' }, { head: 'Fire NOC given', text: (t) => t.number || '–', note: (t) => (t.validUntil ? `until ${dateText(t.validUntil)}` : ''), noteHead: 'Until', from: 'md' }],
    facts: (t) => [...fact('Kind', t.category), ...fact('Address', t.address), ...fact('Owner', t.ownerName), ...fact('Mobile', t.ownerMobile), ...fact('Size', t.areaSqm ? `${Math.round(t.areaSqm).toLocaleString('en-IN')} sq m` : ''), ...fact('Fire NOC number given', t.number), ...fact('It runs until', t.validUntil ? dateText(t.validUntil) : '')],
    actions: (t) => (t.buildingNo ? this.see(t) : [{ text: 'Put it on the register', ask: (x) => buildingAsk(this.setup(), x) }]), exports: true,
  };

  readonly stations: RegisterSpec<FncStation> = {
    path: '/stations', label: 'Fire stations', one: 'station', many: 'stations', placeholder: 'Station or address', icon: 'ri-truck-line', emptyHeading: 'No fire station yet', emptyText: 'Add the stations, so the time to reach each building can be worked out.',
    id: (s) => s.id, title: (s) => s.name, tag: (s) => (s.open ? { text: 'Answers calls', tone: 'done' } : { text: 'Not working', tone: 'neutral' }),
    columns: [{ head: 'Station', text: (s) => s.name, note: (s) => s.address || '', noteHead: 'Address' }, { head: 'Phone', text: (s) => s.phone || '' }, { head: 'Fire engines', text: (s) => String(s.engines), num: true }], facts: (s) => [...fact('Address', s.address), ...fact('Phone', s.phone), ...fact('Fire engines', s.engines)],
    actions: () => [{ text: 'Change', ask: (s) => stationAsk(s) }], add: [{ text: 'Add a station', ask: () => stationAsk() }],
  };

  readonly hydrants: RegisterSpec<FncHydrant> = {
    path: '/hydrants', label: 'Hydrants', one: 'hydrant', many: 'hydrants', placeholder: 'Hydrant or pressure zone', icon: 'ri-drop-line', emptyHeading: 'No hydrant here', emptyText: 'Hydrants come from the Water module.',
    id: (h) => h.id, title: (h) => h.name, tag: (h) => WATER[h.state], groupKey: 'view', stateHead: 'Water',
    groups: [{ value: '', text: 'All', count: (p) => p.counts?.ALL }, { value: 'BROKEN', text: 'Not working', count: (p) => p.counts?.BROKEN }, { value: 'WEAK', text: 'Weak', count: (p) => p.counts?.WEAK }, { value: 'UNTESTED', text: 'Not tested', count: (p) => p.counts?.UNTESTED }, { value: 'GOOD', text: 'Good', count: (p) => p.counts?.GOOD }],
    columns: [{ head: 'Hydrant', text: (h) => h.name, note: (h) => h.id, noteHead: 'Number' }, { head: 'Zone', text: (h) => h.pressureZone || '', from: 'md' }, { head: 'Pressure', text: (h) => bars(h.bar), num: true }, { head: 'Tested', text: (h) => dateText(h.testedAt), note: (h) => h.testedBy || '', noteHead: 'By' }],
    facts: (h) => [...fact('Number', h.id, true), ...fact('Zone', h.pressureZone), ...fact('Size', h.sizeMm ? `${h.sizeMm} mm` : ''), ...fact('Pressure', h.bar == null ? '' : bars(h.bar)), ...fact('Tested', h.testedAt ? `${dateText(h.testedAt)}${h.testedBy ? ', ' + h.testedBy : ''}` : ''), ...fact('Note', h.testNote || h.note), ...fact('Water last checked it', h.checkedOn ? dateText(h.checkedOn) : '')],
    actions: () => [{ text: 'Record a pressure test', ask: hydrantAsk }], exports: true,
  };

  /** Red where something is wrong, whichever list it is. */
  marks(rows: any[]): UchMark[] {
    const spec = ({ buildings: this.buildings(), unsafe: this.unsafe, fires: this.fires(), stations: this.stations, hydrants: this.hydrants } as Record<string, RegisterSpec<any>>)[this.page()];
    return rows.map((r) => ({ r, lat: r.latitude ?? r.lat, lng: r.longitude ?? r.lng })).filter((m) => m.lat != null && m.lng != null).map(({ r, lat, lng }) => {
      const t: { text: string; tone: PjTone } = spec.tag(r);
      return { id: spec.id(r), kind: 'booking', icon: spec.icon, lat, lng, title: spec.title(r), text: t.text, full: t.tone === 'problem', go: r.buildingNo ? 'building/' + r.buildingNo : '' };
    });
  }

  goTo(where: string): void {
    if (where) this.navigate.emit(where);
  }
}
