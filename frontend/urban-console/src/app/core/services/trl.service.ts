import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize, map } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import { TrlAccess, TrlCategory, TrlClass, TrlWard } from '../models/trl.model';
import { PjPage } from '../../shared/ui/register';
import type { RegisterApi } from '../../shared/register';

/**
 * Module 5 (TRL) API client, the same shape as Property Tax, Water and Finance: bearer token, X-Tenant-ID and X-Sub-Tenant-ID
 * on every call, the city as the data tenant, and a count of running requests for the workspace's progress bar.
 */
@Injectable({ providedIn: 'root' })
export class TrlService {
  private http = inject(HttpClient);
  private auth = inject(KeycloakAuthService);
  private baseUrl = `${environment.apiUrl}/trl`;
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(): HttpHeaders {
    // The console's tenant is the State and its sub-tenant the city; the register belongs to the city.
    const city = this.auth.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    return new HttpHeaders({
      Authorization: `Bearer ${this.auth.getToken()}`,
      'X-Tenant-ID': city || this.auth.getTenantId(),
      'X-Sub-Tenant-ID': city,
      'X-Silent-Request': 'true',
    });
  }

  private params(values: { [key: string]: any } = {}): HttpParams {
    let p = new HttpParams();
    Object.keys(values).forEach((k) => {
      const v = values[k];
      if (v !== undefined && v !== null && v !== '') p = p.set(k, String(v));
    });
    return p;
  }

  get<T = any>(path: string, query: { [key: string]: any } = {}): Observable<T> {
    return this.track(this.http.get<T>(`${this.baseUrl}${path}`, { headers: this.headers(), params: this.params(query) }));
  }

  post<T = any>(path: string, body: any = {}): Observable<T> {
    return this.track(this.http.post<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  put<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.put<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  remove<T = any>(path: string): Observable<T> {
    return this.track(this.http.delete<T>(`${this.baseUrl}${path}`, { headers: this.headers() }));
  }

  /** This client as the shared lists and forms use it; a form says where its photos go. */
  readonly forms: RegisterApi = {
    get: (path, query) => this.get(path, query), post: (path, body) => this.post(path, body), put: (path, body) => this.put(path, body),
    upload: (blob, name, to) => this.upload(new File([blob], name, { type: blob.type }), to || undefined),
  };

  /** Sends a file (a photo or a PDF), for an application or an inspection report; the answer names it by a reference. */
  upload(file: File, path = '/portal/uploads'): Observable<{ ref: string; fileName: string; sizeBytes: number }> {
    const body = new FormData();
    body.append('file', file, file.name);
    return this.track(this.http.post<{ ref: string; fileName: string; sizeBytes: number }>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  /** A document behind sign-in, as a file the browser can open. */
  blob(path: string): Observable<Blob> {
    return this.track(this.http.get(`${this.baseUrl}${path}`, { headers: this.headers(), responseType: 'blob' }));
  }

  access(): Observable<TrlAccess> {
    return this.get<TrlAccess>('/access');
  }

  wards(): Observable<TrlWard[]> {
    return this.get<PjPage<TrlWard>>('/wards', { limit: 100 }).pipe(map((p) => p.items));
  }

  /** Fee classes, in schedule order (a city has a handful). */
  classes(activeOnly = false): Observable<TrlClass[]> {
    return this.get<PjPage<TrlClass>>('/classes', { activeOnly, limit: 100 }).pipe(map((p) => p.items));
  }

  /** Trades in use, for pickers. */
  categories(): Observable<TrlCategory[]> {
    return this.get<PjPage<TrlCategory>>('/categories', { activeOnly: true, limit: 100 }).pipe(map((p) => p.items));
  }
}
