import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, GrvArticle } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { ARTICLE_KINDS, SERVICES, papersFromText, papersToText } from '../knowledge-utils';

/** Writing or changing one article (SRS GRV-FR-026). Saving it also counts as looking it over. */
@Component({
  selector: 'app-grv-article-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      @if (question()) { <p class="ptx-muted">Someone asked: “{{ question()!.text }}”</p> }
      <pj-field label="What it is">
        <select class="pj-input" [(ngModel)]="f.kind">@for (k of kinds; track k.code) { <option [value]="k.code">{{ k.text }}</option> }</select>
      </pj-field>
      <pj-field label="Title" hint="The question as a citizen would ask it"><input class="pj-input" maxlength="200" [(ngModel)]="f.titleEn" /></pj-field>
      <pj-field label="Text" hint="Short sentences: what to do, in order"><textarea class="pj-input" rows="6" maxlength="5000" [(ngModel)]="f.bodyEn"></textarea></pj-field>
      <pj-field label="Title in Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="300" [(ngModel)]="f.titleTe" /></pj-field>
      <pj-field label="Text in Telugu" [optional]="true" hint="Without it, people reading in Telugu see the English"><textarea class="pj-input" lang="te" rows="6" maxlength="8000" [(ngModel)]="f.bodyTe"></textarea></pj-field>
      <pj-field label="Papers to bring" [optional]="f.kind !== 'CHECKLIST'" hint="One on each line; add the Telugu after a | sign"><textarea class="pj-input" rows="4" [(ngModel)]="f.papers"></textarea></pj-field>
      <pj-field label="Words people use" [optional]="true" hint="Separated by commas, in English and Telugu. The assistant finds the article by them"><textarea class="pj-input" rows="2" [(ngModel)]="f.keywords"></textarea></pj-field>
      <pj-field label="Kept by">
        <select class="pj-input" [(ngModel)]="f.departmentCode">
          @if (cityWide()) { <option value="">The grievance cell</option> }
          @for (d of departments; track d.code) { <option [value]="d.code">{{ d.nameEn }}</option> }
        </select>
      </pj-field>
      <pj-field label="Service it leads to" [optional]="true"><select class="pj-input" [(ngModel)]="f.moduleCode"><option value="">None</option>@for (s of services; track s.code) { <option [value]="s.code">{{ s.text }}</option> }</select></pj-field>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.published" /><span>Published: citizens can read it, and the assistant answers from it</span></label>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ article() ? 'Save' : 'Add it' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>`,
})
export class GrvArticleEditComponent implements OnInit {
  readonly article = input<GrvArticle | null>(null);
  readonly question = input<{ id: string; text: string; language: string } | null>(null);
  readonly access = input.required<GrvAccess>();
  readonly saved = output<GrvArticle>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly kinds = ARTICLE_KINDS;
  readonly services = SERVICES;
  readonly busy = signal(false);
  readonly error = signal('');
  departments: { code: string; nameEn: string }[] = [];
  f = { kind: 'FAQ', titleEn: '', titleTe: '', bodyEn: '', bodyTe: '', papers: '', keywords: '', departmentCode: '', moduleCode: '', published: false };

  cityWide(): boolean {
    return this.access().cityWide;
  }

  ngOnInit(): void {
    const own = this.access().officerOf ?? [];
    this.departments = this.access().departments.filter((d) => d.isActive && (this.cityWide() || own.includes(d.code)));
    const a = this.article();
    const q = this.question();
    if (a) {
      this.f = { kind: a.kind, titleEn: a.titleEn, titleTe: a.titleTe || '', bodyEn: a.bodyEn, bodyTe: a.bodyTe || '', papers: papersToText(a.documents), keywords: (a.keywords ?? []).join(', '),
        departmentCode: a.departmentCode || '', moduleCode: a.moduleCode || '', published: !!a.published };
    } else {
      this.f.departmentCode = this.cityWide() ? '' : this.departments[0]?.code || '';
      if (q) this.f[q.language === 'te' ? 'titleTe' : 'titleEn'] = q.text;
    }
  }

  save(): void {
    const f = this.f;
    const missing = f.titleEn.trim().length < 5 ? 'Write the title, as a citizen would ask it.' : f.bodyEn.trim().length < 10 ? 'Write the text.'
      : f.kind === 'CHECKLIST' && !papersFromText(f.papers).length ? 'List at least one paper to bring.' : '';
    this.error.set(missing);
    if (missing) return;
    const body = {
      kind: f.kind, titleEn: f.titleEn.trim(), titleTe: f.titleTe.trim() || null, bodyEn: f.bodyEn.trim(), bodyTe: f.bodyTe.trim() || null, documents: papersFromText(f.papers),
      keywords: f.keywords.split(',').map((k) => k.trim()).filter(Boolean), departmentCode: f.departmentCode || null, moduleCode: f.moduleCode || null, published: f.published,
      ...(this.question() ? { answersQuestionId: this.question()!.id } : {}),
    };
    this.busy.set(true);
    const a = this.article();
    (a ? this.grv.put<GrvArticle>(`/knowledge/${a.id}`, body) : this.grv.post<GrvArticle>('/knowledge', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
