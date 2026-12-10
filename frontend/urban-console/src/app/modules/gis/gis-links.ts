import { Router } from '@angular/router';

/**
 * Where the City Map sends a citizen to act on what they see: their own Property Tax, Water and Trade Licence pages, opened on
 * the property or connection in question. Each module checks on the server that it is really theirs.
 */
export const citizenLinks = {
  payTax: (router: Router, upin: string) => router.navigate(['/modules/ptx', 'home'], { queryParams: { upin } }),
  payWater: (router: Router, consumerNo: string) => router.navigate(['/modules/wtr', 'citizen', 'pay'], { queryParams: { consumerNo } }),
  waterComplaints: (router: Router, consumerNo: string) =>
    router.navigate(['/modules/wtr', 'citizen', 'complaints'], { queryParams: { consumerNo } }),
  applyWater: (router: Router) => router.navigate(['/modules/wtr', 'citizen', 'apply']),
  myLicences: (router: Router) => router.navigate(['/modules/trl', 'mine']),
};

/** A licensed trade's record in Trade Licences, for staff. */
export const openLicence = (router: Router, licenceNo: string) => router.navigate(['/modules/trl', 'trades', licenceNo]);
