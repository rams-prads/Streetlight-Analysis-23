import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvKind, GrvSubcategory } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { limitText, subNote } from '../kind-utils';
import { GrvKindEditComponent } from './grv-kind-edit.component';
import { GrvSubcategoryEditComponent } from './grv-subcategory-edit.component';

describe('Kinds of complaint and their sub-categories', () => {
  const sent: any[] = [];
  const light = {
    code: 'LIGHT_OUT', nameEn: 'Street light not working', slaHours: 48, defaultPriority: 'NORMAL', requestType: 'COMPLAINT', moduleCode: 'SLM', onSite: true,
    escalation: [], keywords: ['street light'], isActive: true, subcategories: [] as GrvSubcategory[],
  } as unknown as GrvKind;
  const api = { put: (path: string, body: any) => { sent.push(['put', path, body]); return of(light); }, post: (path: string, body: any) => { sent.push(['post', path, body]); return of(light); } };

  beforeEach(() => {
    sent.length = 0;
    TestBed.configureTestingModule({ imports: [GrvKindEditComponent, GrvSubcategoryEditComponent], providers: [{ provide: GrvService, useValue: api }] });
  });

  it('sends the whole rule back, with names split at the commas', () => {
    const f = TestBed.createComponent(GrvKindEditComponent);
    f.componentRef.setInput('kind', light);
    f.componentRef.setInput('departments', []);
    f.componentRef.setInput('modules', []);
    f.detectChanges();
    f.componentInstance.f.escalation = 'ee@city, , commissioner@city';
    f.componentInstance.save();
    expect(sent[0][1]).toBe('/taxonomy/LIGHT_OUT');
    expect(sent[0][2]).toEqual({ requestType: 'COMPLAINT', slaHours: 48, defaultPriority: 'NORMAL', moduleCode: 'SLM', onSite: true,
      escalation: ['ee@city', 'commissioner@city'], keywords: ['street light'], isActive: true });
  });

  it('asks a new kind for its name and department', () => {
    const f = TestBed.createComponent(GrvKindEditComponent);
    f.componentRef.setInput('departments', []);
    f.componentRef.setInput('modules', []);
    f.detectChanges();
    f.componentInstance.save();
    expect(sent.length).toBe(0);
    expect(f.componentInstance.error()).toContain('department');
  });

  it('leaves a sub-category to follow its kind when nothing is filled in', () => {
    const f = TestBed.createComponent(GrvSubcategoryEditComponent);
    f.componentRef.setInput('kind', light);
    f.detectChanges();
    f.componentInstance.f.nameEn = ' Pole leaning ';
    f.componentInstance.save();
    expect(sent[0]).toEqual(['post', '/taxonomy/LIGHT_OUT/subcategories', { nameEn: 'Pole leaning', nameTe: null, slaHours: null, requestType: null, keywords: [], isActive: true }]);
  });

  it('says only what differs from the kind', () => {
    expect(limitText(48)).toBe('48 hours');
    expect(limitText(360)).toBe('15 days');
    expect(subNote({ slaHours: 4, requestType: null, isActive: true } as GrvSubcategory)).toBe('4 hours');
    expect(subNote({ slaHours: null, requestType: null, isActive: true } as GrvSubcategory)).toBe('');
  });
});
