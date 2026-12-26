import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Observable } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { GisConfig } from '../../../core/models/gis.model';
import { TplService } from '../../../core/services/tpl.service';

/** Which city a public page is about: the link names it. */
export function cityOf(route: ActivatedRoute): string {
  return (route.snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
}

/** The module's API as someone sees it who has not signed in: the same calls, answered by the open pages of the city in the link. */
@Injectable()
export class TplPublicService extends TplService {
  readonly city = cityOf(inject(ActivatedRoute));
  protected override readonly base = `${environment.apiUrl}/tpl/public`;

  protected override headers(json = true): HttpHeaders {
    const h = new HttpHeaders({ 'X-Silent-Request': 'true' });
    return json ? h.set('Content-Type', 'application/json') : h;
  }

  protected override params(values: Record<string, any> = {}): HttpParams {
    return super.params(values).set('tenant', this.city);
  }
}

/** Stands in for the City Map's service on the open pages: the maps there only ask what to be drawn on, and where the city is. */
@Injectable()
export class TplPublicMap {
  private http = inject(HttpClient);
  private city = cityOf(inject(ActivatedRoute));

  config(): Observable<GisConfig> {
    return this.http.get<GisConfig>(`${environment.apiUrl}/tpl/public/map`, { headers: { 'X-Silent-Request': 'true' }, params: { tenant: this.city } });
  }
}
