import { inject } from '@angular/core';
import { Router, Routes, UrlMatchResult, UrlSegment } from '@angular/router';
import { KeycloakAuthService } from './core/services/keycloak.service';
import { DashboardComponent } from './modules/dashboard/dashboard.component';
import { AuthComponent } from './modules/auth/auth.component';
import { AdminDashboardComponent } from './modules/admin/admin-dashboard.component';

/**
 * Property Tax (Module 1) and Water (Module 2) have their own screens, so the old landing page is not where staff and citizens
 * start: everyone except the Super Admin is sent to their own module (the one they used last, else the first they are assigned),
 * and a Water officer therefore opens Water without switching to it.
 */
const ptxHome = () => {
  const auth = inject(KeycloakAuthService);
  if (auth.isSuperAdmin()) return true;
  const home = auth.homeModuleRoute();
  if (home) return inject(Router).createUrlTree([home]);
  return auth.activeModule().code === 'PTX' ? inject(Router).createUrlTree(['/modules/ptx']) : true;
};

/** Every workspace route needs a real sign-in for this tab: the session (token) lives per-tab, not shared across the browser. */
const authGuard = () => {
  const auth = inject(KeycloakAuthService);
  return auth.isAuthenticated() ? true : inject(Router).createUrlTree(['/login']);
};

/** The Super Admin console is for super_admin/system_admin only - no other signed-in role may land here. */
const superAdminGuard = () => {
  const auth = inject(KeycloakAuthService);
  return auth.isSuperAdmin() ? true : inject(Router).createUrlTree(['/dashboard']);
};

/** Property Tax pages: modules/ptx/:section with an optional :view (a part of the section chosen in the sidebar). */
export function ptxPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'ptx') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Finance pages: modules/fin/:section with an optional :view (for example vouchers/new). */
export function finPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'fin') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Trade Licences pages: modules/trl/:section with an optional :view (a trade's licence number under trades). */
export function trlPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'trl') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** User Charges pages: modules/uch/:section with an optional :view (an account number under accounts). */
export function uchPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'uch') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Town Planning pages: modules/tpl/:section with an optional :view (an application's or a plan's number). */
export function tplPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'tpl') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Pages of the stores: modules/inv/:section with an optional :view (a request's number, an item's or a store's code). */
export function invPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'inv') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** A label scanned in a store: s/i/ITEM, s/b/STORE/SHELF or s/t/TOOL. */
export function invLabel(segments: UrlSegment[]): UrlMatchResult | null {
  return segments[0]?.path === 's' && (segments.length === 3 || segments.length === 4) ? { consumed: segments } : null;
}

/** Town Planning's pages for anyone: public/planning/:section, with a paper's number after `paper`. */
export function tplPublicPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 2 || segments.length > 4 || segments[0].path !== 'public' || segments[1].path !== 'planning') return null;
  const posParams: { [name: string]: UrlSegment } = {};
  if (segments[2]) posParams['section'] = segments[2];
  if (segments[3]) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Water pages: modules/wtr/:section with an optional :view (a part of the section chosen in the sidebar). */
export function waterPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'wtr') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Grievance pages: modules/grv/:section with an optional :view (a part of the section chosen in the sidebar). */
export function grvPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'grv') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Building Permissions pages: modules/bpm/:section with an optional :view (a filter of the register, or an application number). */
export function bpmPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'bpm') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

/** Fire NOC pages: modules/fnc/:section with an optional :view (a filter of the register, or an application number). */
export function fncPage(segments: UrlSegment[]): UrlMatchResult | null {
  if (segments.length < 3 || segments.length > 4 || segments[0].path !== 'modules' || segments[1].path !== 'fnc') return null;
  const posParams: { [name: string]: UrlSegment } = { section: segments[2] };
  if (segments.length === 4) posParams['view'] = segments[3];
  return { consumed: segments, posParams };
}

export const routes: Routes = [
  { path: '', redirectTo: 'dashboard', pathMatch: 'full' },
  { path: 'login', component: AuthComponent },
  // a QR label on a street light, a bin...: keeps the code, then goes through the usual sign-in
  { path: 'q/:code', loadComponent: () => import('./modules/grievance/scan-link.component').then((m) => m.GrvScanLinkComponent) },
  // a city's published accounts, open to anyone (FIN-F27)
  { path: 'public/accounts', loadComponent: () => import('./modules/public-accounts/public-accounts.component').then((m) => m.PublicAccountsComponent) },
  // check a trade licence, open to anyone: where the code on a licence leads (TRL-T01)
  { path: 'public/licence', loadComponent: () => import('./modules/trade-licences/public/trl-public-check.component').then((m) => m.TrlPublicCheckComponent) },
  { path: 'public/licence/:no', loadComponent: () => import('./modules/trade-licences/public/trl-public-check.component').then((m) => m.TrlPublicCheckComponent) },
  // what the city promises street vendors, open to anyone (Trade Licences)
  { path: 'public/vending-charter', loadComponent: () => import('./modules/trade-licences/public/trl-public-charter.component').then((m) => m.TrlPublicCharterComponent) },
  // check a receipt or a road permit, open to anyone: where the code printed on it leads
  { path: 'public/charge', loadComponent: () => import('./modules/user-charges/public/uch-public-check.component').then((m) => m.UchPublicCheckComponent) },
  // the QR code at a parking place (User Charges)
  { path: 'park/:code', loadComponent: () => import('./modules/user-charges/bay-link').then((m) => m.UchBayLinkComponent) },
  { path: 'public/charge/:no', loadComponent: () => import('./modules/user-charges/public/uch-public-check.component').then((m) => m.UchPublicCheckComponent) },
  // building permits given on the owner's word, open to anyone to look at and object to (Building Permissions)
  { path: 'public/building-permits', loadComponent: () => import('./modules/building-permissions/public/bpm-public.component').then((m) => m.BpmPublicComponent) },
  // buildings the city has named as unsafe, and a check of the code on a fire safety notice, open to anyone (Fire NOC)
  { path: 'public/unsafe-buildings', loadComponent: () => import('./modules/fire-noc/public/fnc-public.component').then((m) => m.FncPublicComponent) },
  // check a plot, the city's plans, approved layouts, an application's status and a paper, open to anyone (Town Planning)
  { matcher: tplPublicPage, loadComponent: () => import('./modules/town-planning/public/tpl-public.component').then((m) => m.TplPublicComponent) },
  { path: 'dashboard', component: DashboardComponent, canActivate: [authGuard, ptxHome] },
  { path: 'admin', component: AdminDashboardComponent, canActivate: [authGuard, superAdminGuard] },
  { path: 'admin/:section', component: AdminDashboardComponent, canActivate: [authGuard, superAdminGuard] },
  { path: 'admin/:section/:sub', component: AdminDashboardComponent, canActivate: [authGuard, superAdminGuard] },
  // Module 1 - Property Tax & Revenue Management (lazy loaded)
  { path: 'modules/ptx', redirectTo: 'modules/ptx/home', pathMatch: 'full' },
  {
    // one route for /modules/ptx/:section and /modules/ptx/:section/:view, so the shell and its sidebar stay put between pages
    matcher: ptxPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/property-tax/ptx-shell.component').then((m) => m.PtxShellComponent),
  },
  // Module 2 - Water & Utility Billing (lazy loaded)
  { path: 'modules/wtr', redirectTo: 'modules/wtr/overview', pathMatch: 'full' },
  {
    // one route for /modules/wtr/:section and /modules/wtr/:section/:view, so the shell and its sidebar stay put between pages
    matcher: waterPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/water/water-shell.component').then((m) => m.WaterShellComponent),
  },
  // Module 4 - Finance & Accounting (lazy loaded)
  { path: 'modules/fin', redirectTo: 'modules/fin/home', pathMatch: 'full' },
  {
    matcher: finPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/finance/finance-shell.component').then((m) => m.FinanceShellComponent),
  },
  // Module 5 - Trade Licences (lazy loaded)
  { path: 'modules/trl', redirectTo: 'modules/trl/trades', pathMatch: 'full' },
  {
    matcher: trlPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/trade-licences/trl-shell.component').then((m) => m.TrlShellComponent),
  },
  // Module 6 - User Charges (lazy loaded)
  { path: 'modules/uch', redirectTo: 'modules/uch/home', pathMatch: 'full' },
  {
    matcher: uchPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/user-charges/uch-shell.component').then((m) => m.UchShellComponent),
  },
  // Module 13 - Town Planning (lazy loaded)
  { path: 'modules/tpl', redirectTo: 'modules/tpl/home', pathMatch: 'full' },
  {
    matcher: tplPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/town-planning/tpl-shell.component').then((m) => m.TplShellComponent),
  },
  // Module 17 - Inventory and Stores (lazy loaded)
  { path: 'modules/inv', redirectTo: 'modules/inv/home', pathMatch: 'full' },
  {
    matcher: invPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/inventory/inv-shell.component').then((m) => m.InvShellComponent),
  },
  { matcher: invLabel, loadComponent: () => import('./modules/inventory/inv-link').then((m) => m.InvLinkComponent) },
  // Module 3 - Citizen Service Desk & Grievance (lazy loaded)
  { path: 'modules/grv', redirectTo: 'modules/grv/overview', pathMatch: 'full' },
  {
    // one route for /modules/grv/:section and /modules/grv/:section/:view, so the shell and its sidebar stay put between pages
    matcher: grvPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/grievance/grv-shell.component').then((m) => m.GrvShellComponent),
  },
  // Fire NOC (Phase 2, lazy loaded)
  { path: 'modules/fnc', redirectTo: 'modules/fnc/overview', pathMatch: 'full' },
  {
    matcher: fncPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/fire-noc/fnc-shell.component').then((m) => m.FncShellComponent),
  },
  // Building Permissions (Phase 2, lazy loaded)
  { path: 'modules/bpm', redirectTo: 'modules/bpm/overview', pathMatch: 'full' },
  {
    matcher: bpmPage,
    canActivate: [authGuard],
    loadComponent: () => import('./modules/building-permissions/bpm-shell.component').then((m) => m.BpmShellComponent),
  },
  // City Map: one map every module publishes its layers to (SRS v2 4.2), for staff and citizens (lazy loaded with the map library)
  {
    path: 'gis',
    canActivate: [authGuard],
    loadComponent: () => import('./modules/gis/gis-workspace.component').then((m) => m.GisWorkspaceComponent),
  },
  // The component page: every shared component in every state (docs/PUROJAS_DESIGN_SYSTEM.md, phase 2)
  {
    path: 'design-system',
    canActivate: [authGuard],
    loadComponent: () => import('./modules/design-system/design-system.component').then((m) => m.DesignSystemComponent),
  },
  { path: '**', redirectTo: 'dashboard' }
];
