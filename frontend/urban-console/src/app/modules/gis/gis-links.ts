import { Router } from '@angular/router';

/**
 * Where the City Map sends a citizen to act on what they see: their own Property Tax and Water pages, opened on the property or
 * connection in question. Both modules check on the server that it is really theirs.
 */
export const citizenLinks = {
  payTax: (router: Router, upin: string) => router.navigate(['/modules/ptx', 'home'], { queryParams: { upin } }),
  payWater: (router: Router, consumerNo: string) => router.navigate(['/modules/wtr', 'citizen', 'pay'], { queryParams: { consumerNo } }),
  waterComplaints: (router: Router, consumerNo: string) =>
    router.navigate(['/modules/wtr', 'citizen', 'complaints'], { queryParams: { consumerNo } }),
  applyWater: (router: Router) => router.navigate(['/modules/wtr', 'citizen', 'apply']),
};

/** ₹ with paise, Indian grouping; "Nothing due" for zero or credit. */
export function rupees(amount: number | null | undefined, nothing: string): string {
  const v = Number(amount || 0);
  return v > 0 ? `₹${v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : nothing;
}
