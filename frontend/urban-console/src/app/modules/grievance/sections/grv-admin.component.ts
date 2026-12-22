import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvCategory, GrvDepartment, GrvMessage, GrvSetting } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { grvErrorText, whenText } from '../grv-utils';

/** Plain names for the rules the grievance cell may change, and for the parts of each. */
const RULE_NAMES: { [key: string]: string } = {
  'priority.slaFactor': 'Time limit by priority', 'vip.priority': 'Priority for VIP references', duplicate: 'Possible repeats',
  'reopen.days': 'Reopening', 'reopen.flag': 'Reopened again and again', 'autoClose.days': 'Closing without feedback', audit: 'Quality checks',
  evidence: 'Photos at the place', 'evidence.officeKinds': 'Settled at a desk', extension: 'More time', otp: 'One-time codes', reminder: 'Reminder before the time limit',
};
const PART_NAMES: { [key: string]: string } = {
  NORMAL: 'Normal (times the limit)', HIGH: 'High (times the limit)', URGENT: 'Urgent (times the limit)', radiusM: 'Within metres',
  days: 'Within days', ticketTimes: 'Times one complaint', officerTimes: 'Times for one person', categoryTimes: 'Times for one kind', textSimilarity: 'Words alike (0 to 1)', samplePercent: 'Share picked, in percent', sampleMinimum: 'Never fewer than',
  maxHours: 'Most hours one request may ask', maxCount: 'Most extensions per complaint', minutes: 'Code works for minutes',
  sharePercent: 'When this percent of the time is left', hoursBefore: 'But no earlier than this many hours before',
  maxPerHour: 'Codes per mobile per hour', maxAttempts: 'Wrong tries allowed',
};

/**
 * The grievance cell's settings (GRV-G09, G10, G15, G16): who in each department gets each ward's complaints and who they
 * move up to, the time limit of each kind of complaint, the rules (all from the database, never in code), and the log of
 * every message sent through the stand-in sender.
 */
@Component({
  selector: 'app-grv-admin',
  standalone: true,
  imports: [FormsModule, ...PJ_UI, PtxOutcomeComponent],
  templateUrl: './grv-admin.component.html',
})
export class GrvAdminComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() part = 'departments';
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly whenText = whenText;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly failed = signal(false);

  readonly depts = signal<GrvDepartment[] | null>(null);
  /** Editable copies, by department code. */
  people: { [code: string]: { officer: string; field: string; escalation: string } } = {};
  cats: { [code: string]: { slaHours: number; defaultPriority: string; isActive: boolean; keywords: string } } = {};

  readonly rules = signal<GrvSetting[] | null>(null);
  values: { [key: string]: any } = {};

  messages!: PtxRegister<GrvMessage>;

  get canManage(): boolean {
    return this.access.permissions.includes('settings.manage');
  }

  ngOnInit(): void {
    if (this.part === 'messages') {
      this.messages = new PtxRegister<GrvMessage>((q) => this.grv.get<Page<GrvMessage>>('/notifications', q), { channel: '' }, {
        channel: (v) => v,
      });
      this.messages.load();
    } else if (this.part === 'rules') {
      this.loadRules();
    } else {
      this.loadDepts();
    }
  }

  // ---- departments and time limits ----
  loadDepts(): void {
    this.failed.set(false);
    this.grv.get<GrvDepartment[]>('/departments').subscribe({
      next: (list) => {
        this.depts.set(list);
        for (const d of list) {
          this.people[d.code] = {
            officer: d.officer?.username || '', field: (d.field || []).map((p) => p?.username).join(', '),
            escalation: (d.escalation || []).map((p) => p?.username).join(', '),
          };
          for (const c of d.categories) {
            this.cats[c.code] = { slaHours: c.slaHours, defaultPriority: c.defaultPriority, isActive: c.isActive, keywords: c.keywords.join(', ') };
          }
        }
      },
      error: () => this.failed.set(true),
    });
  }

  wardList(d: GrvDepartment): { ward: string; name: string }[] {
    return Object.entries(d.wardAssignees || {}).map(([ward, p]) => ({ ward, name: p?.name || p?.username || '' }))
      .sort((a, b) => Number(a.ward) - Number(b.ward));
  }

  private split(v: string): string[] {
    return (v || '').split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
  }

  saveDept(d: GrvDepartment): void {
    const p = this.people[d.code];
    this.grv.patch<GrvDepartment>(`/departments/${d.code}`, {
      officerUsername: p.officer.trim(), fieldUsernames: this.split(p.field), escalation: this.split(p.escalation),
    }).subscribe({
      next: () => {
        this.notice.set({ tone: 'ok', text: `${d.nameEn}: people saved. New complaints go to them from now on.` });
        this.loadDepts();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `${d.nameEn} was not saved: ${grvErrorText(e)}` }),
    });
  }

  saveCat(c: GrvCategory): void {
    const x = this.cats[c.code];
    if (!(Number(x.slaHours) >= 1)) {
      this.notice.set({ tone: 'error', text: `${c.nameEn}: the time limit must be at least 1 hour.` });
      return;
    }
    this.grv.patch<GrvCategory>(`/categories/${c.code}`, {
      slaHours: Number(x.slaHours), defaultPriority: x.defaultPriority, isActive: x.isActive, keywords: this.split(x.keywords),
    }).subscribe({
      next: () => this.notice.set({ tone: 'ok', text: `${c.nameEn}: saved. New complaints of this kind get ${x.slaHours} hours.` }),
      error: (e) => this.notice.set({ tone: 'error', text: `${c.nameEn} was not saved: ${grvErrorText(e)}` }),
    });
  }

  // ---- rules ----
  loadRules(): void {
    this.failed.set(false);
    this.grv.get<GrvSetting[]>('/settings').subscribe({
      next: (list) => {
        list = list.filter((s) => !s.key.startsWith('rti.') && s.key !== 'guarantee'); // these have their own pages
        this.rules.set(list);
        for (const s of list) this.values[s.key] = Array.isArray(s.value) ? [...s.value] : typeof s.value === 'object' && s.value ? { ...s.value } : s.value;
      },
      error: () => this.failed.set(true),
    });
  }

  ruleName(key: string): string {
    return RULE_NAMES[key] || key;
  }

  partName(key: string): string {
    return PART_NAMES[key] || key;
  }

  /** Every kind of complaint in use, for the rules that name kinds. */
  kinds(): GrvCategory[] {
    return this.access.departments.flatMap((d) => d.categories).filter((c) => c.isActive);
  }

  toggleKind(key: string, code: string): void {
    const on: string[] = this.values[key];
    this.values[key] = on.includes(code) ? on.filter((x) => x !== code) : [...on, code];
  }

  isObject(v: any): boolean {
    return typeof v === 'object' && v !== null;
  }

  keys(v: any): string[] {
    return Object.keys(v || {});
  }

  saveRule(s: GrvSetting): void {
    let value = this.values[s.key];
    if (Array.isArray(value)) {
      // a list of kinds is saved as it stands
    } else if (this.isObject(value)) {
      value = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, typeof s.value[k] === 'number' ? Number(v) : v]));
      if (Object.values(value).some((v) => typeof v === 'number' && !(v >= 0))) {
        this.notice.set({ tone: 'error', text: `${this.ruleName(s.key)}: every number must be 0 or more.` });
        return;
      }
    } else if (typeof s.value === 'number') {
      value = Number(value);
      if (!(value >= 0)) {
        this.notice.set({ tone: 'error', text: `${this.ruleName(s.key)}: enter a number, 0 or more.` });
        return;
      }
    }
    this.grv.put(`/settings/${encodeURIComponent(s.key)}`, { value }).subscribe({
      next: () => {
        this.notice.set({ tone: 'ok', text: `${this.ruleName(s.key)}: saved. It applies from now on.` });
        this.loadRules();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `${this.ruleName(s.key)} was not saved: ${grvErrorText(e)}` }),
    });
  }
}
