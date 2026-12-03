import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import {
  GisConfig, GisFeatureCollection, GisIdentify, GisImportResult, GisLayer, GisPlaces, GisSearchItem, GisShapeKind, GisShapeKindCode, GisWardSummary,
} from '../models/gis.model';

/**
 * City Map API client (/api/v1/gis). Every call carries the bearer token, X-Tenant-ID and X-Sub-Tenant-ID, with the city as the
 * data tenant exactly as Property Tax and Water do. Calls skip the full-screen loader; the map shows its own progress line.
 */
@Injectable({ providedIn: 'root' })
export class GisService {
  private http = inject(HttpClient);
  private authService = inject(KeycloakAuthService);
  private baseUrl = `${environment.apiUrl}/gis`;
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(): HttpHeaders {
    const city = this.authService.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    return new HttpHeaders({
      Authorization: `Bearer ${this.authService.getToken()}`,
      'X-Tenant-ID': city || this.authService.getTenantId(),
      'X-Sub-Tenant-ID': city,
      'X-Silent-Request': 'true',
      'Content-Type': 'application/json',
    });
  }

  private get<T>(path: string, query: { [key: string]: any } = {}): Observable<T> {
    let params = new HttpParams();
    Object.keys(query).forEach((k) => {
      const v = query[k];
      if (v !== undefined && v !== null && v !== '') params = params.set(k, String(v));
    });
    return this.track(this.http.get<T>(`${this.baseUrl}${path}`, { headers: this.headers(), params }));
  }

  config(): Observable<GisConfig> {
    return this.get<GisConfig>('/config');
  }

  layers(): Observable<{ layers: GisLayer[]; total: number }> {
    return this.get('/layers');
  }

  features(layerId: string): Observable<GisFeatureCollection> {
    return this.get<GisFeatureCollection>(`/layers/${encodeURIComponent(layerId)}`);
  }

  search(search: string, skip = 0, limit = 10): Observable<{ items: GisSearchItem[]; total: number }> {
    return this.get('/search', { search, skip, limit });
  }

  identify(lat: number, lng: number): Observable<GisIdentify> {
    return this.get<GisIdentify>('/identify', { lat, lng });
  }

  wardSummary(wardId: string): Observable<GisWardSummary> {
    return this.get<GisWardSummary>(`/wards/${encodeURIComponent(wardId)}/summary`);
  }

  places(): Observable<GisPlaces> {
    return this.get<GisPlaces>('/citizen/places');
  }

  /** Administrators: how much of each kind of shape is surveyed, approximate or missing. */
  shapesStatus(): Observable<{ kinds: GisShapeKind[] }> {
    return this.get('/shapes/status');
  }

  /** Administrators: load surveyed shapes (a GeoJSON FeatureCollection) for one kind of record. */
  importShapes(kind: GisShapeKindCode, featureCollection: any, reason: string): Observable<GisImportResult> {
    return this.track(this.http.post<GisImportResult>(`${this.baseUrl}/import`, { kind, featureCollection, reason }, { headers: this.headers() }));
  }
}
