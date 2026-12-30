import { Component, ElementRef, OnInit, afterRenderEffect, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess, WaterCallType, WaterComplaint, WaterCrew, WaterCrewOptions } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { FieldComponent, MiniMapComponent, TagComponent } from '../../../../shared/ui';
import { InvJobMaterialComponent } from '../../../inventory/parts/inv-job-material.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { callName, callPriorityText, callPriorityTone, hoursText, metresBetween, plural, whenText } from '../../call-utils';
import { compressPhoto, currentPosition, dataUrlToBlob, errorText } from '../../water-utils';
import { complaintSourceText, waterComplaintTag } from '../complaint-panel/water-complaint-panel.component';
import { WaterPhotoComponent } from '../water-photo.component';

type Kind = 'START' | 'CLOSE' | 'MATERIAL' | 'ROAD_CUT' | 'ROAD_DONE' | 'DISPATCH' | 'REASSIGN' | 'SET_CALL' | 'IDENTIFY' | 'LINK' | 'UNLINK' | 'SET_PLACE' | 'RETURN';

const STEPS: { [action: string]: string } = {
  RAISED: 'Received', START: 'Work started', CLOSE: 'Closed as fixed', REASSIGN: 'Given to someone else', ESCALATED: 'Moved up to a senior officer', SET_CALL: 'Sorted again', IDENTIFY: 'Connection found',
  LINK: 'Joined to another', UNLINK: 'Taken apart again', JOINED: 'Another joined this one', DISPATCH: 'Crew sent', SET_PLACE: 'Place corrected', RETURN: 'Sent back to the grievance desk',
  MATERIAL: 'Material used', MATERIAL_REMOVED: 'Material taken off', ROAD_CUT: 'Road cut', ROAD_NOT_CUT: 'No road to repair', ROAD_REPAIRED: 'Road repaired', INCIDENT: 'Problem in the area',
  INCIDENT_LEFT: 'A problem of its own', CONFIRMED: 'The person says it is fixed', REOPENED: 'Opened again', WITHDRAWN: 'Taken back by the grievance desk',
};

/**
 * One complaint, with everything done about it (SRS WTR-FR-028, 029): what it is and whose, the crew sent, photos before and after at the
 * place, materials and the road, repeats joined to it, and what the person said. One action is open at a time.
 */
@Component({
  selector: 'app-water-complaint-work',
  standalone: true,
  imports: [FormsModule, IconComponent, InvJobMaterialComponent, FieldComponent, MiniMapComponent, TagComponent, PtxOutcomeComponent, WaterPhotoComponent],
  templateUrl: './water-complaint-work.component.html',
  styles: ['.wtr-first { margin: 0; white-space: pre-line; }'],
})
export class WaterComplaintWorkComponent implements OnInit {
  readonly complaintNo = input.required<string>();
  readonly access = input.required<WaterAccess>();
  readonly closed = output<void>();
  /** Something was changed: the list behind should reload. */
  readonly changed = output<void>();
  private water = inject(WaterService);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly i18n = inject(WaterI18nService);

  readonly whenText = whenText;
  readonly plural = plural;
  readonly hoursText = hoursText;
  readonly priorityText = callPriorityText;
  readonly priorityTone = callPriorityTone;
  readonly sourceText = complaintSourceText;
  readonly tag = waterComplaintTag;
  readonly round6 = (v: number) => Math.round(v * 1e6) / 1e6;
  readonly name = (c: WaterComplaint) => callName(c, this.i18n.lang(), (k) => this.i18n.t(k));
  readonly open = (c: WaterComplaint) => c.status !== 'CLOSED';

  readonly c = signal<WaterComplaint | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly locating = signal(false);
  readonly chosen = signal<Kind | ''>('');
  readonly types = signal<WaterCallType[]>([]);
  readonly crews = signal<WaterCrew[]>([]);
  readonly people = signal<WaterCrewOptions['people']>([]);
  f: any = {};
  /** The buttons sit far below the top, so the result is brought into view when it appears. */
  private showNotice = afterRenderEffect(() => {
    if (this.notice()) this.host.nativeElement.querySelector('app-ptx-outcome')?.scrollIntoView?.({ block: 'center' });
  });

  readonly canSend = computed(() => this.can('dispatch.manage'));

  readonly choices = computed<{ kind: Kind; label: string; icon: string }[]>(() => {
    const c = this.c();
    if (!c || !this.can('complaint.work')) return [];
    const list: { kind: Kind; label: string; icon: string }[] = [];
    const add = (kind: Kind, label: string, icon: string) => list.push({ kind, label, icon });
    if (this.open(c)) {
      if (!c.joinedTo) {
        if (c.status === 'OPEN') add('START', 'Start the work', 'ri-play-circle-line');
        if (c.status === 'IN_PROGRESS' || !c.ticketNo || !c.onSite) add('CLOSE', 'Close it as fixed', 'ri-checkbox-circle-line');
        add('MATERIAL', 'Add material used', 'ri-tools-line');
        if (!c.roadCut) add('ROAD_CUT', 'The road was cut', 'ri-road-map-line');
      }
      if (this.canSend()) {
        if (!c.joinedTo) {
          add('DISPATCH', 'Send a crew', 'ri-team-line');
          add('REASSIGN', 'Give it to a person', 'ri-user-shared-line');
        }
        add('SET_CALL', 'Correct what it is', 'ri-node-tree');
        add('IDENTIFY', c.consumerNo ? 'Another connection' : 'Whose connection', 'ri-drop-line');
        add('SET_PLACE', 'Correct the place', 'ri-map-pin-line');
        if (c.joinedTo) add('UNLINK', 'Not the same problem', 'ri-link-unlink');
        else add('LINK', 'Join to a repeat', 'ri-git-merge-line');
      }
      if (c.ticketNo) add('RETURN', 'Not Water’s work', 'ri-arrow-go-back-line');
    }
    if (c.roadCut && !c.roadRestoredAt) add('ROAD_DONE', 'The road is repaired', 'ri-road-map-line');
    return list;
  });

  ngOnInit(): void {
    this.load();
    this.water.get<Page<WaterCallType>>('/call-types', { active: true, limit: 100 }).subscribe({ next: (p) => this.types.set(p.items), error: () => this.types.set([]) });
    if (this.canSend()) {
      this.water.get<Page<WaterCrew>>('/crews', { limit: 100 }).subscribe({ next: (p) => this.crews.set(p.items.filter((k) => k.isActive)), error: () => this.crews.set([]) });
      this.water.get<WaterCrewOptions>('/crew-options').subscribe({ next: (o) => this.people.set(o.people), error: () => this.people.set([]) });
    }
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(): void {
    this.failed.set('');
    this.water.get<WaterComplaint>(`/complaints/${encodeURIComponent(this.complaintNo())}`).subscribe({
      next: (d) => { this.c.set(d); this.choose(''); },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  choose(kind: Kind | ''): void {
    this.chosen.set(kind);
    this.f = { remark: '', photoRef: '', latitude: null, longitude: null, crewId: '', assignTo: '', callCode: this.c()?.callCode || '', consumerNo: '', complaintNo: '', item: '', quantity: '', unit: '', tried: false };
  }

  stepText(a: string): string {
    return STEPS[a] || (a || '').charAt(0) + (a || '').slice(1).toLowerCase().replace(/_/g, ' ');
  }

  foundText(how: string | null | undefined): string {
    return ({ NUMBER: 'From the number given', TEXT: 'From the number in their words', MOBILE: 'From their mobile number', PLACE: 'From the place', STAFF: 'Found by staff' } as Record<string, string>)[how || ''] || '';
  }

  answerText(a: string | null | undefined): string {
    return ({ WAITING: 'Asked if it is fixed; no answer yet', FIXED: 'It is fixed', NOT_FIXED: 'It is not fixed', NO_ANSWER: 'Did not answer in time' } as Record<string, string>)[a || ''] || '';
  }

  asksPhoto(): boolean {
    return this.chosen() === 'CLOSE' || (this.chosen() === 'START' && !!this.c()?.onSite && !!this.c()?.ticketNo);
  }

  /** How far this device is from the place, once both are known. */
  placeText(): string {
    const c = this.c();
    if (c?.latitude == null || c.longitude == null) return 'Location added';
    const m = metresBetween(this.f.latitude, this.f.longitude, c.latitude, c.longitude);
    return `${m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`} from the place`;
  }

  remarkLabel(): string {
    switch (this.chosen()) {
      case 'START': return 'What you found';
      case 'CLOSE': return 'What was done (the person reads it)';
      case 'ROAD_CUT': return 'Where, and how much';
      case 'ROAD_DONE': return 'What was done';
      case 'REASSIGN': return 'Why it moves';
      case 'DISPATCH': return 'Note for the crew';
      case 'SET_PLACE': return 'Why the place is changed';
      case 'RETURN': return 'Why it is not Water’s work (the grievance desk reads it)';
      default: return '';
    }
  }

  doText(): string {
    switch (this.chosen()) {
      case 'START': return 'Start the work';
      case 'CLOSE': return 'Close it as fixed';
      case 'DISPATCH': return 'Send the crew';
      case 'LINK': return 'Join them';
      case 'UNLINK': return 'Take them apart';
      case 'RETURN': return 'Send it back';
      default: return 'Save';
    }
  }

  /** What is missing before this can be sent, and under which field it shows. */
  problem(): { field: string; text: string } | null {
    const f = this.f;
    const r = (f.remark || '').trim();
    const no = (field: string, text: string) => ({ field, text });
    switch (this.chosen()) {
      case 'START': case 'CLOSE':
        if (this.asksPhoto() && !f.photoRef) return no('photo', this.chosen() === 'START' ? 'Take a photo before the work starts.' : 'Attach a photo of the work done.');
        if (this.asksPhoto() && this.c()?.onSite && f.latitude == null) return no('place', 'Share this device’s location, so the photo shows where it was taken.');
        return r.length < 3 ? no('remark', 'Write a short note (3 letters or more).') : null;
      case 'DISPATCH': return f.crewId ? null : no('crew', 'Choose the crew to send.');
      case 'REASSIGN': return !f.assignTo ? no('who', 'Choose who to give it to.') : r.length < 3 ? no('remark', 'Say why it moves (3 letters or more).') : null;
      case 'SET_CALL': return !f.callCode || f.callCode === this.c()?.callCode ? no('call', 'Choose something other than what it is now.') : null;
      case 'IDENTIFY': return f.consumerNo.trim() ? null : no('consumer', 'Enter the consumer number.');
      case 'LINK': return f.complaintNo.trim() ? null : no('into', 'Enter the number of the other complaint.');
      case 'SET_PLACE': return f.latitude == null ? no('place', 'Mark the right place on the map.') : r.length < 5 ? no('remark', 'Say why the place is changed (5 letters or more).') : null;
      case 'MATERIAL':
        if (f.item.trim().length < 2) return no('item', 'Enter the material.');
        if (!(Number(f.quantity) > 0)) return no('quantity', 'Enter a quantity above 0.');
        return f.unit.trim() ? null : no('unit', 'Enter the unit.');
      case 'ROAD_CUT': return r.length < 5 ? no('remark', 'Say where the road is cut and how much (5 letters or more).') : null;
      case 'RETURN': return r.length < 5 ? no('remark', 'Say why it is not Water’s work (5 letters or more).') : null;
      default: return null;
    }
  }

  err(field: string): string {
    const p = this.f.tried ? this.problem() : null;
    return p?.field === field ? p.text : '';
  }

  async attach(ev: Event): Promise<void> {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    const failed = (text: string) => { this.uploading.set(false); el.value = ''; this.notice.set({ tone: 'error', text: `The photo was not added: ${text}` }); };
    try {
      this.water.upload(dataUrlToBlob(await compressPhoto(file)), 'photo.jpg').subscribe({
        next: (r) => {
          this.f.photoRef = r.ref;
          this.uploading.set(false);
          if (this.c()?.onSite && this.f.latitude == null) this.locate(); // the photo and the place go together
        },
        error: (e) => failed(errorText(e)),
      });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  async locate(): Promise<void> {
    this.locating.set(true);
    try {
      const p = await currentPosition();
      this.f.latitude = p.lat;
      this.f.longitude = p.lng;
    } catch (e: any) {
      this.notice.set({ tone: 'warn', text: `The location could not be read: ${e?.message || 'the device did not give one'}.` });
    } finally {
      this.locating.set(false);
    }
  }

  submit(): void {
    this.f.tried = true;
    if (this.problem()) return;
    const f = this.f;
    const kind = this.chosen() as Kind;
    const at = `/complaints/${encodeURIComponent(this.complaintNo())}`;
    const remark = (f.remark || '').trim() || null;
    switch (kind) {
      case 'START': case 'CLOSE': case 'REASSIGN':
        return this.send(this.water.post(`${at}/actions`, { action: kind, remark, photoRef: f.photoRef || null, assignTo: f.assignTo || null, latitude: f.latitude, longitude: f.longitude }), {
          START: 'Work started. The person is told.', CLOSE: 'Closed. The person is told and asked if it is fixed.', REASSIGN: 'Given to them. They are told.' }[kind]);
      case 'MATERIAL': return this.send(this.water.post(`${at}/materials`, { item: f.item.trim(), quantity: `${f.quantity}`.trim(), unit: f.unit.trim() }));
      case 'ROAD_CUT': return this.send(this.water.post(`${at}/road`, { cut: true, note: remark }));
      case 'ROAD_DONE': return this.send(this.water.post(`${at}/road`, { cut: true, restored: true, note: remark }));
      default:
        return this.send(this.water.post(`${at}/triage`, { action: kind, remark, callCode: kind === 'SET_CALL' ? f.callCode : null, consumerNo: f.consumerNo.trim() || null,
          complaintNo: f.complaintNo.trim().toUpperCase() || null, crewId: f.crewId || null, latitude: f.latitude, longitude: f.longitude }));
    }
  }

  join(no: string): void {
    this.send(this.water.post(`/complaints/${encodeURIComponent(this.complaintNo())}/triage`, { action: 'LINK', complaintNo: no }));
  }

  removeMaterial(id: string): void {
    this.send(this.water.delete(`/complaints/${encodeURIComponent(this.complaintNo())}/materials/${id}`));
  }

  private send(call: Observable<any>, done?: string): void {
    this.busy.set(true);
    call.subscribe({
      next: (r) => {
        this.busy.set(false);
        this.notice.set({ tone: 'ok', text: done || `${r.message}.` });
        this.changed.emit();
        this.load();
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` });
      },
    });
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
