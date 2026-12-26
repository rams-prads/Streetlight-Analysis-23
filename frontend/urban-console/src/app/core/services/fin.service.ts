import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer, forkJoin } from 'rxjs';
import { finalize, map } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import { FinAccess, FinCodeName, FinHead, FinVoucherRow, FinWard } from '../models/fin.model';
import { PjPage } from '../../shared/ui/register';
import { FinCodeRules, FinOffice } from '../../modules/finance/offices/fin-offices';

/**
 * Module 4 (FIN) API client, the same shape as Property Tax and Water: bearer token, X-Tenant-ID and X-Sub-Tenant-ID on every
 * call, the city as the data tenant, and a count of running requests for the workspace's progress bar.
 */
@Injectable({ providedIn: 'root' })
export class FinService {
  private http = inject(HttpClient);
  private auth = inject(KeycloakAuthService);
  private baseUrl = `${environment.apiUrl}/fin`;
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(): HttpHeaders {
    // The console's tenant is the State and its sub-tenant the city; the books belong to the city.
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

  /** A file the server writes (CSV exports). */
  download(path: string, query: { [key: string]: any } = {}): Observable<Blob> {
    return this.track(this.http.get(`${this.baseUrl}${path}`, { headers: this.headers(), params: this.params(query), responseType: 'blob' }));
  }

  access(): Observable<FinAccess> {
    return this.get<FinAccess>('/access');
  }

  /** Accounts that can take entries, matching what is typed (code or name). */
  findHeads(search: string, extra: { [key: string]: any } = {}, limit = 20): Observable<FinHead[]> {
    return this.get<PjPage<FinHead>>('/heads', { search, postingOnly: true, activeOnly: true, limit, ...extra }).pipe(map((p) => p.items));
  }

  funds(): Observable<FinCodeName[]> {
    return this.get<PjPage<FinCodeName>>('/funds', { activeOnly: true, limit: 100 }).pipe(map((p) => p.items));
  }

  functions(): Observable<FinCodeName[]> {
    return this.get<PjPage<FinCodeName>>('/functions', { activeOnly: true, limit: 100 }).pipe(map((p) => p.items));
  }

  /** Who answers for money: the functionaries in use. */
  functionaries(): Observable<FinCodeName[]> {
    return this.get<PjPage<FinCodeName>>('/functionaries', { activeOnly: true, limit: 100 }).pipe(map((p) => p.items));
  }

  codeRules(): Observable<FinCodeRules> {
    return this.get<FinCodeRules>('/code-rules');
  }

  /** The offices that keep their own accounts, or none where the city keeps one set of books. */
  officesInUse(): Observable<FinOffice[]> {
    return forkJoin([this.codeRules(), this.get<PjPage<FinOffice>>('/offices', { limit: 100 })]).pipe(map(([rules, p]) => (rules.officesFrom ? p.items : [])));
  }

  wards(): Observable<FinWard[]> {
    return this.get<PjPage<FinWard>>('/wards', { limit: 100 }).pipe(map((p) => p.items));
  }

  findVouchers(search: string, limit = 8): Observable<FinVoucherRow[]> {
    return this.get<PjPage<FinVoucherRow>>('/vouchers', { search, limit }).pipe(map((p) => p.items));
  }
}
