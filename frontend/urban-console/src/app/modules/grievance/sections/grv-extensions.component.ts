import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvExtension } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { grvErrorText, whenText } from '../grv-utils';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/**
 * Requests for more time on a complaint (GRV-G13). The grievance cell and the Commissioner decide them; the person who asked
 * cannot. Field staff and officers see the ones they asked for.
 */
@Component({
  selector: 'app-grv-extensions',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, PtxOutcomeComponent, GrvTicketDrawerComponent],
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @let r = list;
    <section class="ptx-register" aria-label="Requests for more time">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search requests" placeholder="Complaint number or reason" [(query)]="r.search" (search)="r.reload()"
          [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Show">
            <select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">
              @for (o of statuses; track o.value) { <option [value]="o.value" [selected]="r.filters()['status'] === o.value">{{ o.label }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state heading="We could not load the requests" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Requests for more time, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Complaint</th><th scope="col" class="pj-col-md">Why</th><th scope="col">Asked</th><th scope="col">Decision</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="5" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (e of r.rows(); track e.id) {
                  <tr class="pj-row">
                    <td><button type="button" class="pj-row-link pj-mono" (click)="opened.set(e.ticketNo!)">{{ e.ticketNo }}</button>
                      <span class="pj-cell-sub">{{ e.description }}</span></td>
                    <td class="pj-col-md">{{ e.reason }}<span class="ptx-cell-note">by {{ e.requestedByName }}, {{ whenText(e.requestedAt) }}</span></td>
                    <td><b>{{ e.hours }} hours</b><span class="ptx-cell-note">now due {{ whenText(e.slaDueAt) }}</span></td>
                    <td>
                      @if (e.status === 'PENDING' && canDecide && e.requestedBy !== access.username) {
                        @if (deciding() === e.id) {
                          <div class="grv-decide">
                            <pj-field label="Note" [optional]="true" [error]="tried() && !(remark || '').trim() ? 'Say why the time is not given' : ''">
                              <input class="pj-input" [(ngModel)]="remark" autocomplete="off" />
                            </pj-field>
                            <div class="pj-btn-row">
                              <button type="button" class="pj-btn pj-btn-main" (click)="decide(e, 'APPROVE')">Give {{ e.hours }} hours</button>
                              <button type="button" class="pj-btn pj-btn-danger" (click)="decide(e, 'REJECT')">Refuse</button>
                              <button type="button" class="pj-btn pj-btn-tertiary" (click)="deciding.set('')">Cancel</button>
                            </div>
                          </div>
                        } @else {
                          <button type="button" class="pj-btn pj-btn-secondary" (click)="startDeciding(e.id)">Decide</button>
                        }
                      } @else {
                        <pj-tag [tone]="tone(e)">{{ word(e) }}</pj-tag>
                        @if (e.decisionRemark) { <span class="ptx-cell-note">{{ e.decisionRemark }}</span> }
                      }
                    </td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-time-line" heading="No requests" text="Requests for more time on a complaint appear here." />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="request" many="requests"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (opened()) { <app-grv-ticket-drawer [ticketNo]="opened()" [access]="access" (closed)="opened.set('')" (changed)="r.load()" /> }
  `,
})
export class GrvExtensionsComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly whenText = whenText;
  readonly statuses = [
    { value: 'PENDING', label: 'Waiting for a decision' },
    { value: 'APPROVED', label: 'Given' },
    { value: 'REJECTED', label: 'Refused' },
    { value: '', label: 'Any' },
  ];
  list!: PtxRegister<GrvExtension>;
  canDecide = false;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly opened = signal('');
  readonly deciding = signal('');
  readonly tried = signal(false);
  remark = '';

  ngOnInit(): void {
    this.canDecide = this.access.permissions.includes('extension.decide');
    this.list = new PtxRegister<GrvExtension>((q) => this.grv.get<Page<GrvExtension>>('/extensions', q), { status: 'PENDING' }, {
      status: (v) => this.statuses.find((s) => s.value === v)?.label || v,
    });
    this.list.load();
  }

  startDeciding(id: string): void {
    this.deciding.set(id);
    this.remark = '';
    this.tried.set(false);
  }

  decide(e: GrvExtension, decision: 'APPROVE' | 'REJECT'): void {
    this.tried.set(true);
    if (decision === 'REJECT' && !this.remark.trim()) return;
    this.grv.post<any>(`/extensions/${e.id}/decide`, { decision, remark: this.remark.trim() || null }).subscribe({
      next: (r) => {
        this.deciding.set('');
        this.notice.set({ tone: 'ok', text: r.status === 'APPROVED'
          ? `${e.ticketNo}: ${e.hours} more hours given. It is now due ${whenText(r.slaDueAt)}; the citizen is told.`
          : `${e.ticketNo}: more time refused. The person who asked is told.` });
        this.list.load();
      },
      error: (err) => this.notice.set({ tone: 'error', text: `Nothing was decided: ${grvErrorText(err)}` }),
    });
  }

  tone(e: GrvExtension): PjTone {
    return e.status === 'APPROVED' ? 'done' : e.status === 'REJECTED' ? 'problem' : 'pending';
  }

  word(e: GrvExtension): string {
    return e.status === 'APPROVED' ? 'Given' : e.status === 'REJECTED' ? 'Refused' : 'Waiting';
  }
}
