import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvHotspot } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { compressPhoto, dataUrlToBlob, dayText, grvErrorText, plural } from '../grv-utils';
import { HOTSPOT_STATES, afterText, hotspotTag } from '../hotspot-utils';
import { GrvPhotoComponent } from '../parts/grv-photo.component';
import { GrvSpotsMapComponent } from '../parts/grv-spots-map.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/** Hotspots and preventive work (SRS GRV-FR-028): where the same complaint keeps coming from, and the work to stop it. */
@Component({
  selector: 'app-grv-hotspots',
  standalone: true,
  imports: [...PJ_UI, FormsModule, PtxOutcomeComponent, GrvPhotoComponent, GrvSpotsMapComponent, GrvTicketDrawerComponent],
  templateUrl: './grv-hotspots.component.html',
})
export class GrvHotspotsComponent implements OnInit {
  @Input() access!: GrvAccess;
  /** "late": straight to the work past its date. */
  @Input() part = '';
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly plural = plural;
  readonly states = HOTSPOT_STATES;
  readonly tag = hotspotTag;
  readonly afterText = afterText;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly detail = signal<GrvHotspot | null>(null);
  readonly mode = signal<'' | 'order' | 'done' | 'dismiss'>('');
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly error = signal('');
  readonly ticket = signal('');
  f = { text: '', dueOn: '', photoRef: '' };

  readonly list = new PtxRegister<GrvHotspot>((q) => this.grv.get<Page<GrvHotspot>>('/hotspots', q), { status: '', wardId: '', late: '' }, {
    status: (v) => HOTSPOT_STATES.find((s) => s.code === v)?.text || v, wardId: (v) => wardText(this.access.wards, v), late: () => 'Work past its date',
  });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const h = this.detail();
    if (!h) return [];
    return [
      { label: 'Complaints', value: `${h.complaints}, from ${dayText(h.firstAt)} to ${dayText(h.lastAt)}` },
      { label: 'Where', value: [h.assetName && `${h.assetName} (${h.assetCode})`, h.address, h.wardNumber && `Ward ${h.wardNumber} · ${h.wardName}`].filter((x, i, a) => x && a.indexOf(x) === i).join(', ') || 'Not known' },
      { label: 'Department', value: h.departmentEn },
      ...(h.settledNote ? [{ label: 'Why it was set aside', value: `${h.settledNote} (${h.settledByName}, ${dayText(h.settledAt)})` }] : []),
    ];
  });
  readonly work = computed<PjSummaryRow[]>(() => {
    const o = this.detail()?.order;
    if (!o) return [];
    return [
      { label: 'Order', value: o.orderNo }, { label: 'What to do', value: o.work }, { label: 'Given to', value: o.givenToName || 'The department' },
      { label: 'Finish by', value: dayText(o.dueOn) + (o.late ? ' (late)' : '') }, { label: 'Ordered by', value: `${o.orderedByName}, ${dayText(o.orderedAt)}` },
      ...(o.doneAt ? [{ label: 'Done', value: `${dayText(o.doneAt)}, ${o.doneByName}: ${o.doneNote}` }] : []),
    ];
  });

  ngOnInit(): void {
    if (this.part === 'late') this.list.setFilter('late', 'true');
    else this.list.load();
  }

  where(h: GrvHotspot): string {
    return h.assetName || h.address || (h.wardNumber ? `Ward ${h.wardNumber}` : 'Place not known');
  }

  open(h: GrvHotspot): void {
    this.mode.set('');
    this.detail.set(h);
    this.list.open(h);
    this.grv.get<GrvHotspot>(`/hotspots/${h.id}`).subscribe({ next: (d) => { if (this.list.panelRow()?.id === d.id) this.detail.set(d); }, error: (e) => this.error.set(grvErrorText(e)) });
  }

  mayFinish(h: GrvHotspot): boolean {
    return h.status === 'ORDERED' && this.access.permissions.includes('ticket.work');
  }

  start(mode: 'order' | 'done' | 'dismiss'): void {
    this.f = { text: '', dueOn: '', photoRef: '' };
    this.error.set('');
    this.mode.set(mode);
  }

  async attach(ev: Event): Promise<void> {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.uploading.set(true);
    try {
      this.grv.upload(dataUrlToBlob(await compressPhoto(file)), 'photo.jpg').subscribe({
        next: (r) => { this.f.photoRef = r.ref; this.uploading.set(false); },
        error: (e) => { this.uploading.set(false); this.error.set(`The photo was not added: ${grvErrorText(e)}`); },
      });
    } catch (e: any) {
      this.uploading.set(false);
      this.error.set(e?.message || 'The photo could not be read.');
    }
  }

  send(h: GrvHotspot): void {
    const { text, dueOn, photoRef } = this.f;
    const mode = this.mode();
    const missing = mode === 'order' ? (text.trim().length < 10 ? 'Say what is to be done.' : !dueOn ? 'Choose the date to finish by.' : '')
      : text.trim().length < 5 ? (mode === 'done' ? 'Say what was done.' : 'Say why no work is needed.') : '';
    this.error.set(missing);
    if (missing) return;
    const t = text.trim();
    const body = mode === 'order' ? { work: t, dueOn } : mode === 'done' ? { note: t, photoRef: photoRef || null } : { reason: t };
    this.busy.set(true);
    this.grv.post<GrvHotspot>(`/hotspots/${h.id}/${mode}`, body).subscribe({
      next: (x) => {
        this.busy.set(false);
        this.mode.set('');
        this.list.closePanel();
        this.notice.set({ tone: 'ok', text: mode === 'order' ? `${x.order!.orderNo} is ordered, to finish by ${dayText(x.order!.dueOn)}.` : mode === 'done' ? `${x.order!.orderNo} is done. Complaints from here on show whether it helped.` : 'Set aside. It comes back only if as many complaints come again.' });
        this.list.load();
      },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
