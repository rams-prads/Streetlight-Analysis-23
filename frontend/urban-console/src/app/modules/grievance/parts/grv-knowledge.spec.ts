import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvAccess } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { papersFromText, papersToText } from '../knowledge-utils';
import { takeDraft } from '../report-draft';
import { GrvArticleEditComponent } from './grv-article-edit.component';
import { GrvChatComponent } from './grv-chat.component';

describe('Guides and the assistant', () => {
  it('reads papers one on a line, with their Telugu', () => {
    const papers = papersFromText('Sale deed | విక్రయ పత్రం\n\n  Aadhaar card ');
    expect(papers).toEqual([{ en: 'Sale deed', te: 'విక్రయ పత్రం' }, { en: 'Aadhaar card', te: null }]);
    expect(papersFromText(papersToText(papers))).toEqual(papers);
  });

  it('carries what was typed to the complaint form, once', () => {
    TestBed.configureTestingModule({
      imports: [GrvChatComponent],
      providers: [{ provide: GrvService, useValue: { post: () => of({ id: 'q', kind: 'REPORT', language: 'en', text: 'This sounds like garbage.', categoryCode: 'GARBAGE' }) } }],
    });
    const f = TestBed.createComponent(GrvChatComponent);
    f.detectChanges();
    let went = '';
    f.componentInstance.navigate.subscribe((x) => (went = x));
    f.componentInstance.ask('Garbage not lifted for days');
    f.detectChanges();
    const report = [...f.nativeElement.querySelectorAll('button')].find((b: HTMLElement) => b.textContent!.trim() === 'Report it') as HTMLButtonElement;
    report.click();
    expect(went).toBe('citizen/report');
    expect(takeDraft()).toEqual({ description: 'Garbage not lifted for days', categoryCode: 'GARBAGE' });
    expect(takeDraft()).toBeNull();
  });

  it('lets a department officer write only for their own departments, and wants a paper on a checklist', () => {
    const sent: any[] = [];
    const access = { permissions: ['knowledge.manage'], officerOf: ['WATER'], departments: [{ code: 'WATER', nameEn: 'Water', isActive: true }, { code: 'REVENUE', nameEn: 'Revenue', isActive: true }] } as unknown as GrvAccess;
    TestBed.configureTestingModule({ imports: [GrvArticleEditComponent], providers: [{ provide: GrvService, useValue: { post: (_: string, b: any) => { sent.push(b); return of(b); } } }] });
    const f = TestBed.createComponent(GrvArticleEditComponent);
    f.componentRef.setInput('access', access);
    f.componentRef.setInput('question', { id: 'q1', text: 'నీళ్లు ఎప్పుడు వస్తాయి?', language: 'te' });
    f.detectChanges();
    const c = f.componentInstance;
    expect(c.departments.map((d) => d.code)).toEqual(['WATER']);
    expect(c.f.titleTe).toContain('నీళ్లు');
    Object.assign(c.f, { kind: 'CHECKLIST', titleEn: 'When does water come?', bodyEn: 'Twice a day in every ward.' });
    c.save();
    expect(c.error()).toContain('paper');
    c.f.papers = 'A bill';
    c.save();
    expect(sent[0]).toMatchObject({ departmentCode: 'WATER', answersQuestionId: 'q1', documents: [{ en: 'A bill', te: null }] });
  });
});
