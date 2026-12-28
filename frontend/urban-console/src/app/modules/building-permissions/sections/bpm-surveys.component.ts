import { Component, computed, inject, output, signal, viewChild } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { TplMapComponent } from '../../town-planning/parts/tpl-map.component';
import { BpmFind, BpmSurvey, findLines, findPins, findShapes, findTag } from '../bpm-drawing';
import { sqm, today } from '../bpm-utils';

const KINDS = [{ value: 'DRONE', text: 'Drone flight' }, { value: 'SATELLITE', text: 'Satellite picture' }, { value: 'GROUND', text: 'Ground survey' }];
const STATES = [{ value: 'NO_PERMIT', text: 'No permit found' }, { value: 'BEYOND', text: 'Far more than the permit' }, { value: 'OVER', text: 'More than the permit' }, { value: 'EARLY', text: 'Built before the work was reported' }, { value: 'OK', text: 'As permitted' }];

export function surveyAsk(): Ask {
  return {
    heading: 'Load a survey', path: '/surveys', saveText: 'Compare with the permits', intro: 'The outlines of the buildings are laid over the permits. An officer looks at each difference before anything is sent on.',
    fields: [
      { key: 'kind', label: 'How it was made', kind: 'choice', options: KINDS, value: 'DRONE' }, { key: 'source', label: 'Who made it, and where', kind: 'text', min: 3, max: 200 }, { key: 'takenOn', label: 'Day it was made', kind: 'date', max: today() },
      { key: 'accuracyM', label: 'A wall may be out by (m)', kind: 'number', min: 0, max: 10, optional: true, hint: 'From the surveyor’s report. Left empty, the usual for this kind is taken' },
      { key: 'features', label: 'The outlines', kind: 'mapfile', hint: 'A GeoJSON file with one outline for each building; height_m gives its height' },
    ],
    done: (s: BpmSurvey) => `${s.surveyNo}: ${plural(s.outlines, 'building')} compared, ${s.waiting ? `${s.waiting} to look at` : 'nothing to look at'}.${s.known ? ` ${s.known} stood there before permits were kept here.` : ''}${s.problems.length ? ` Left out: ${s.problems.slice(0, 3).join('; ')}.` : ''}`,
  };
}

export function findAsk(f: BpmFind): Ask {
  const able = f.state !== 'OK' || f.limits.some((l) => !l.approximate);
  return {
    heading: 'What to do about it', path: `/survey-finds/${f.id}`, saveText: 'Save', intro: f.appNo ? 'Town Planning sends someone to measure it. Nothing is charged on a picture alone.' : 'No permit was found within reach of this building. It may be older, or a permit may be marked at another place.',
    fields: [
      { key: 'answer', label: 'Decision', kind: 'choice', value: able ? '' : 'LEFT', options: [...(able ? [{ value: 'SENT', text: 'Send it to Town Planning', help: 'A case is opened there' }] : []), { value: 'LEFT', text: 'Nothing has to be done', help: 'Say why' }] },
      { key: 'note', label: 'Why', kind: 'long', min: 3, max: 500, when: (v) => v['answer'] === 'LEFT' }, { key: 'more', label: 'What else they should know', kind: 'long', max: 400, optional: true, when: (v) => v['answer'] === 'SENT' },
    ],
    body: (v) => ({ answer: v['answer'], note: v['note'] || v['more'] || null }), done: (x: BpmFind) => (x.caseNo ? `Sent to Town Planning as ${x.caseNo}.` : 'Saved. Nothing is sent.'),
  };
}

/** Surveys from above: the outlines of a drone flight or a satellite picture against the permits, and what an officer did about each difference. */
@Component({
  selector: 'app-bpm-surveys',
  standalone: true,
  imports: [WorkRegisterComponent, TplMapComponent],
  template: `
    <div class="bpm-tabs" role="group" aria-label="What to show"><button type="button" [attr.aria-pressed]="!list()" (click)="list.set(false)">What was found</button><button type="button" [attr.aria-pressed]="list()" (click)="list.set(true)">Surveys</button></div>
    @if (only() && !list()) { <p class="bpm-only">Only what survey <b class="pj-mono">{{ only() }}</b> shows. <button type="button" class="pj-link bpm-touch" (click)="only.set('')">Show every survey</button></p> }
    @if (list()) { <pj-work-register [spec]="surveys" [api]="bpm" /> } @else {
      <ng-template #more let-f><div class="bpm-find-map"><app-tpl-map [marked]="shapes([f])" [browse]="true" [start]="{ landUse: false, roads: true, areas: true }" [label]="'Map of ' + f.name" height="280px" /></div></ng-template>
      <ng-template #map let-rows><app-tpl-map [marked]="pins(rows)" [browse]="true" [start]="{ landUse: false, roads: true, areas: true }" [legend]="legend" label="Map of what the surveys found" height="min(66vh, 600px)" (chosen)="show($event, rows)" /></ng-template>
      @for (s of [only()]; track s) { <pj-work-register [spec]="finds()" [api]="bpm" [more]="more" [mapView]="map" /> }
    }
  `,
  styles: `:host { display: flex; flex-direction: column; gap: var(--pj-space-4); min-width: 0; } .bpm-find-map { margin-top: var(--pj-space-4); }`,
})
export class BpmSurveysComponent {
  readonly navigate = output<string>();
  readonly bpm = inject(BpmService);
  readonly list = signal(false);
  /** The survey whose finds are shown; empty for all of them. */
  readonly only = signal('');
  private register = viewChild(WorkRegisterComponent);
  readonly shapes = findShapes;
  readonly pins = findPins;
  readonly legend = [{ token: '--pj-problem-ink', look: '', en: 'No permit, or far more', te: 'అనుమతి లేదు' }, { token: '--pj-saffron', look: '', en: 'More, or too early', te: 'ఎక్కువ' }, { token: '--pj-done-ink', look: '', en: 'As permitted', te: 'అనుమతి ప్రకారం' }, { token: '--pj-slate', look: '', en: 'Already answered', te: 'సమాధానం ఇచ్చారు' }];
  private readonly load = { text: 'Load a survey', ask: surveyAsk };

  readonly finds = computed<RegisterSpec<BpmFind>>(() => ({
    path: '/survey-finds', label: 'What the surveys found', one: 'building', many: 'buildings', placeholder: 'Building, permit, survey or case number', icon: 'ri-building-2-line', emptyHeading: 'No building here', emptyText: 'Load a survey, and what differs from the permits is listed here.', query: this.only() ? { survey: this.only() } : {},
    id: (f) => f.id, title: (f) => f.name, tag: findTag, groupKey: 'waiting', groups: [{ value: 'true', text: 'To look at' }, { value: '', text: 'All' }], filters: [{ key: 'state', label: 'What was found', options: STATES }],
    columns: [{ head: 'Building', text: (f) => f.name, note: (f) => f.permitNo || 'No permit', noteHead: 'Permit' }, { head: 'On the ground', text: (f) => sqm(f.areaSqm), num: true }, { head: 'Permitted', text: (f) => (f.rows[0] ? sqm(f.rows[0].approved) : '–'), num: true }, { head: 'Height', text: (f) => (f.heightM ? `${f.heightM} m` : '–'), num: true, from: 'md' }, { head: 'Survey', text: (f) => f.surveyNo, from: 'lg' }],
    facts: (f) => [...fact('Permit', f.permitNo || 'None found'), ...fact('Address', f.address), ...findLines(f), ...f.limits.flatMap((l) => fact('Stands inside', `${l.name}, ${l.sharePct}% of it${l.approximate ? ' (the map is approximate here)' : ''}`)), ...fact('Survey', f.surveyNo), ...fact('Town Planning case', f.caseNo), ...fact('Note', f.note),
      ...fact('Decided', f.answeredBy ? `${f.answeredBy}, ${dateText(f.answeredAt)}` : '')],
    actions: (f) => [...(!f.answer && (f.state !== 'OK' || f.limits.length) ? [{ text: 'Decide', ask: () => findAsk(f) }] : []), ...(f.appNo ? [{ text: 'Open the application', run: () => this.navigate.emit('application/' + f.appNo) }] : [])], add: [this.load], exports: true,
  }));

  readonly surveys: RegisterSpec<BpmSurvey> = {
    path: '/surveys', label: 'Surveys', one: 'survey', many: 'surveys', placeholder: 'Survey number, who made it, or who loaded it', icon: 'ri-map-2-line', emptyHeading: 'No survey yet', emptyText: 'Load the outlines of a drone flight or a satellite picture to compare them with the permits.',
    id: (s) => s.surveyNo, title: (s) => `${s.kindText}, ${dateText(s.takenOn)}`, tag: (s) => (s.waiting ? { text: `${s.waiting} to look at`, tone: 'pending' } : { text: 'All answered', tone: 'done' }),
    columns: [{ head: 'Survey', text: (s) => s.kindText, note: (s) => s.surveyNo, noteHead: 'Number' }, { head: 'Made by', text: (s) => s.source }, { head: 'Made on', text: (s) => dateText(s.takenOn) }, { head: 'Buildings', text: (s) => String(s.outlines), num: true }],
    facts: (s) => [...fact('Made by', s.source), ...fact('Made on', dateText(s.takenOn)), ...fact('A wall may be out by', `${s.accuracyM} m`), ...fact('A height may be out by', `${s.heightAccuracyM} m`), ...fact('Buildings', s.outlines), ...STATES.flatMap((x) => fact(x.text, s.counts[x.value])), ...fact('Stood there before', s.known || ''), ...fact('Left out', s.problems.join('; ')),
      ...fact('Loaded', `${s.loadedBy}, ${dateText(s.loadedAt)}`)],
    actions: (s) => [{ text: 'See its buildings', run: () => { this.only.set(s.surveyNo); this.list.set(false); } }], add: [this.load], exports: true,
  };

  show(id: string, rows: BpmFind[]): void {
    const f = rows.find((r) => r.id === id);
    if (f) this.register()?.open(f);
  }
}
