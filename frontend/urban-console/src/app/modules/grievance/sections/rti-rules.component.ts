import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, GrvSetting, RtiGround } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { grvErrorText } from '../grv-utils';

/** Plain names for each RTI time limit. */
const TIME_NAMES: { [k: string]: string } = {
  replyDays: 'Days to reply', lifeLibertyHours: 'Hours to reply where life or liberty is at stake', apioExtraDays: 'Extra days when an assistant PIO receives it',
  transferDays: 'Days to transfer to another office', firstAppealWithinDays: 'Days to file a first appeal', firstAppealDecideDays: 'Days to decide a first appeal',
  firstAppealMaxDays: 'Most days to decide, with reasons', secondAppealWithinDays: 'Days to file a second appeal',
  complianceDays: 'Days for the PIO to comply with an appeal order', reminderDays: 'Remind the PIO this many days before',
  departmentDays: 'Days a department has to answer a PIO', returnDays: 'Days to file a return after its quarter or year ends',
  thirdPartyNoticeDays: 'Days to write to a third party', thirdPartyAnswerDays: 'Days a third party has to answer', thirdPartyReplyDays: 'Days to reply when a third party is asked',
};

/**
 * The RTI rules (GRV-G20..G24), kept by the RTI cell as data: fees, every time limit, the grounds a PIO may give for withholding,
 * and the Information Commission for second appeals. Defaults follow the RTI Act 2005; the state's rules may differ.
 */
@Component({
  selector: 'app-rti-rules',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, PtxOutcomeComponent],
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (failed()) {
      <pj-error-state heading="We could not load the RTI rules" (retry)="load()" />
    } @else if (loaded()) {
      <div class="wtr-grid two">
        <section class="ptx-home-panel wtr-section" aria-labelledby="rti-r-fees">
          <h2 class="wtr-block-title" id="rti-r-fees">Fees</h2>
          <p class="ptx-muted">{{ describe('rti.fees') }}</p>
          <div class="wtr-form-grid">
            <pj-field label="Application fee (Rs)"><input class="pj-input short" type="number" min="0" [(ngModel)]="fees.application" [disabled]="!canManage" /></pj-field>
            <pj-field label="Fee per page copied (Rs)"><input class="pj-input short" type="number" min="0" step="any" [(ngModel)]="fees.perPage" [disabled]="!canManage" /></pj-field>
          </div>
          <label class="pj-choice"><input type="checkbox" [(ngModel)]="fees.bplExempt" [disabled]="!canManage" /><span>People below the poverty line pay nothing</span></label>
          @if (canManage) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="save('rti.fees', fees)">Save</button></div> }
        </section>

        <section class="ptx-home-panel wtr-section" aria-labelledby="rti-r-sic">
          <h2 class="wtr-block-title" id="rti-r-sic">Second appeals</h2>
          <p class="ptx-muted">{{ describe('rti.secondAppeal') }}</p>
          <pj-field label="Information Commission"><input class="pj-input" [(ngModel)]="sic.commission" [disabled]="!canManage" /></pj-field>
          <p class="pj-citizen-note">{{ sic.linked ? 'Linked: second appeals are sent to the Commission’s system.' : 'Not linked yet: second appeals are recorded by a stand-in, and the RTI cell enters the Commission’s updates by hand.' }}</p>
          @if (canManage) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="save('rti.secondAppeal', sic)">Save</button></div> }
        </section>

        <section class="ptx-home-panel wtr-section" aria-labelledby="rti-r-pen">
          <h2 class="wtr-block-title" id="rti-r-pen">Penalties on officers</h2>
          <p class="ptx-muted">{{ describe('rti.penalty') }}</p>
          <div class="wtr-form-grid">
            <pj-field label="For each day of delay (Rs)"><input class="pj-input short" type="number" min="0" [(ngModel)]="penalty.perDay" [disabled]="!canManage" /></pj-field>
            <pj-field label="At most (Rs)"><input class="pj-input short" type="number" min="0" [(ngModel)]="penalty.maximum" [disabled]="!canManage" /></pj-field>
          </div>
          @if (canManage) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="save('rti.penalty', penalty)">Save</button></div> }
        </section>

        <section class="ptx-home-panel wtr-section" aria-labelledby="rti-r-time">
          <h2 class="wtr-block-title" id="rti-r-time">Time limits</h2>
          <p class="ptx-muted">{{ describe('rti.time') }}</p>
          <div class="wtr-form-grid">
            @for (k of timeKeys; track k) {
              <pj-field [label]="timeName(k)"><input class="pj-input short" type="number" min="1" [(ngModel)]="time[k]" [disabled]="!canManage" /></pj-field>
            }
          </div>
          @if (canManage) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="save('rti.time', time)">Save</button></div> }
        </section>

        <section class="ptx-home-panel wtr-section" aria-labelledby="rti-r-grounds">
          <h2 class="wtr-block-title" id="rti-r-grounds">Grounds for withholding</h2>
          <p class="ptx-muted">{{ describe('rti.refusalGrounds') }}</p>
          <ul class="rti-grounds">
            @for (g of grounds; track $index) {
              <li>
                <input class="pj-input rti-ground-code pj-mono" [(ngModel)]="g.code" [disabled]="!canManage" [attr.aria-label]="'Section, ground ' + ($index + 1)" />
                <input class="pj-input" [(ngModel)]="g.en" [disabled]="!canManage" [attr.aria-label]="'What it means, ground ' + ($index + 1)" />
                @if (canManage) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="grounds.splice($index, 1)">Remove</button> }
              </li>
            }
          </ul>
          @if (canManage) {
            <div class="pj-btn-row">
              <button type="button" class="pj-btn pj-btn-tertiary" (click)="grounds.push({ code: '', en: '' })">Add a ground</button>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="saveGrounds()">Save</button>
            </div>
          }
        </section>
      </div>
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="40%" /><pj-skeleton width="70%" /></div>
    }
  `,
})
export class RtiRulesComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly failed = signal(false);
  readonly loaded = signal(false);
  private settings: GrvSetting[] = [];
  fees: any = {};
  time: any = {};
  timeKeys: string[] = [];
  grounds: RtiGround[] = [];
  sic: any = {};
  penalty: any = {};

  get canManage(): boolean {
    return this.access.permissions.includes('settings.manage');
  }

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<GrvSetting[]>('/settings').subscribe({
      next: (list) => {
        this.settings = list;
        const v = (k: string) => structuredClone(list.find((s) => s.key === k)?.value);
        this.fees = v('rti.fees') || {};
        this.time = v('rti.time') || {};
        this.timeKeys = Object.keys(this.time);
        this.grounds = v('rti.refusalGrounds') || [];
        this.sic = v('rti.secondAppeal') || {};
        this.penalty = v('rti.penalty') || {};
        this.loaded.set(true);
      },
      error: () => this.failed.set(true),
    });
  }

  describe(key: string): string {
    return this.settings.find((s) => s.key === key)?.description || '';
  }

  timeName(k: string): string {
    return TIME_NAMES[k] || k;
  }

  saveGrounds(): void {
    const list = this.grounds.map((g) => ({ code: (g.code || '').trim(), en: (g.en || '').trim() })).filter((g) => g.code || g.en);
    if (list.some((g) => !g.code || !g.en)) {
      this.notice.set({ tone: 'error', text: 'Each ground needs its section and what it means.' });
      return;
    }
    if (new Set(list.map((g) => g.code)).size !== list.length) {
      this.notice.set({ tone: 'error', text: 'Each section can be listed once.' });
      return;
    }
    this.save('rti.refusalGrounds', list);
  }

  save(key: string, raw: any): void {
    let value = raw;
    if (key === 'rti.fees' || key === 'rti.time' || key === 'rti.penalty') {
      value = Object.fromEntries(Object.entries(raw).map(([k, x]) => [k, typeof x === 'boolean' ? x : Number(x)]));
      if (Object.values(value).some((x) => typeof x === 'number' && !(x >= 0))) {
        this.notice.set({ tone: 'error', text: 'Every number has to be zero or more.' });
        return;
      }
    }
    this.grv.put(`/settings/${key}`, { value }).subscribe({
      next: () => {
        this.notice.set({ tone: 'ok', text: 'Saved. It applies to applications and appeals from now on.' });
        this.load();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `Not saved: ${grvErrorText(e)}` }),
    });
  }
}
