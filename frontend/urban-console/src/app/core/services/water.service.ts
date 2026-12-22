import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, defer } from 'rxjs';
import { finalize } from 'rxjs/operators';
import { KeycloakAuthService } from './keycloak.service';
import { environment } from '../../../environments/environment';
import { Page } from '../models/ptx.model';
import {
  ConnectionDetail,
  ConnectionSummary,
  DuesStatus,
  RouteProgress,
  WaterAccess,
  WaterApplication,
  WaterApproval,
  WaterBill,
  WaterComplaint,
  WaterOrder,
  WaterReading,
  WaterReceipt,
} from '../models/water.model';

/**
 * Module 2 (WTR) API client. Every call carries the bearer token, X-Tenant-ID and X-Sub-Tenant-ID. Like Property Tax, calls skip
 * the platform's full-screen loader (X-Silent-Request); the Water shell shows its own slim progress bar, from `pending`.
 */
@Injectable({ providedIn: 'root' })
export class WaterService {
  private http = inject(HttpClient);
  private authService = inject(KeycloakAuthService);
  readonly apiRoot = environment.apiUrl.replace(/\/api\/v1\/?$/, '');
  private baseUrl = `${environment.apiUrl}/water`;
  /** Requests still running; the shell shows a progress bar while any is. */
  readonly pending = signal(0);

  private track<T>(request: Observable<T>): Observable<T> {
    return defer(() => {
      this.pending.update((n) => n + 1);
      return request.pipe(finalize(() => this.pending.update((n) => Math.max(0, n - 1))));
    });
  }

  private headers(json = true): HttpHeaders {
    // The console's tenant is the State (e.g. TG) and its sub-tenant the city (e.g. GWMC). Water records belong to the city
    // (ULB), so the city is the data tenant whenever one is chosen, exactly as for Property Tax.
    const city = this.authService.getSubTenantId() || sessionStorage.getItem('urban_sub_tenant') || '';
    let h = new HttpHeaders({
      Authorization: `Bearer ${this.authService.getToken()}`,
      'X-Tenant-ID': city || this.authService.getTenantId(),
      'X-Sub-Tenant-ID': city,
      'X-Silent-Request': 'true',
    });
    if (json) h = h.set('Content-Type', 'application/json');
    return h;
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

  post<T = any>(path: string, body: any = {}, query: { [key: string]: any } = {}): Observable<T> {
    return this.track(this.http.post<T>(`${this.baseUrl}${path}`, body, { headers: this.headers(), params: this.params(query) }));
  }

  patch<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.patch<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  put<T = any>(path: string, body: any): Observable<T> {
    return this.track(this.http.put<T>(`${this.baseUrl}${path}`, body, { headers: this.headers() }));
  }

  delete<T = any>(path: string): Observable<T> {
    return this.track(this.http.delete<T>(`${this.baseUrl}${path}`, { headers: this.headers() }));
  }

  getText(path: string, query: { [key: string]: any } = {}): Observable<string> {
    return this.track(this.http.get(`${this.baseUrl}${path}`, { headers: this.headers(), params: this.params(query), responseType: 'text' }));
  }

  getBlob(path: string): Observable<Blob> {
    return this.track(this.http.get(`${this.baseUrl}${path}`, { headers: this.headers(false), responseType: 'blob' }));
  }

  // ---- access and code lists ----
  me(): Observable<WaterAccess> {
    return this.get<WaterAccess>('/me');
  }

  // ---- connections (WB-01..WB-08, WB-IR-01) ----
  /** One page of the connection register, with how many match in all. */
  searchConnections(query: { [key: string]: any }): Observable<Page<ConnectionSummary>> {
    return this.get<Page<ConnectionSummary>>('/connections', query);
  }

  connection(consumerNo: string): Observable<ConnectionDetail> {
    return this.get<ConnectionDetail>(`/connections/${encodeURIComponent(consumerNo)}`);
  }

  dues(consumerNo: string): Observable<DuesStatus> {
    return this.get<DuesStatus>(`/connections/${encodeURIComponent(consumerNo)}/dues`);
  }

  bills(consumerNo: string): Observable<WaterBill[]> {
    return this.get<WaterBill[]>(`/connections/${encodeURIComponent(consumerNo)}/bills`);
  }

  bill(billNo: string): Observable<WaterBill> {
    return this.get<WaterBill>(`/bills/${encodeURIComponent(billNo)}`);
  }

  receipt(receiptNo: string): Observable<WaterReceipt> {
    return this.get<WaterReceipt>(`/receipts/${encodeURIComponent(receiptNo)}`);
  }

  readings(query: { [key: string]: any }): Observable<Page<WaterReading>> {
    return this.get<Page<WaterReading>>('/readings', query);
  }

  routes(cycle?: string): Observable<RouteProgress[]> {
    return this.get<RouteProgress[]>('/routes', { cycle });
  }

  applications(query: { [key: string]: any } = {}): Observable<Page<WaterApplication>> {
    return this.get<Page<WaterApplication>>('/applications', query);
  }

  approvals(status = 'PENDING'): Observable<WaterApproval[]> {
    return this.get<WaterApproval[]>('/approvals', { status });
  }

  complaints(query: { [key: string]: any } = {}): Observable<Page<WaterComplaint>> {
    return this.get<Page<WaterComplaint>>('/complaints', query);
  }

  orders(query: { [key: string]: any } = {}): Observable<Page<WaterOrder>> {
    return this.get<Page<WaterOrder>>('/orders', query);
  }

  /** Photo / document upload to separate storage (WB-NF-65). Returns the stored reference. */
  upload(file: Blob, fileName: string): Observable<{ ref: string }> {
    const form = new FormData();
    form.append('file', file, fileName);
    return this.track(this.http.post<{ ref: string }>(`${this.baseUrl}/uploads`, form, { headers: this.headers(false) }));
  }

  /** Full URL anyone can open to check a bill or receipt is genuine (encoded in its QR code). */
  verifyUrl(verifyPath?: string): string {
    return verifyPath ? `${this.apiRoot}${verifyPath}` : '';
  }
}
