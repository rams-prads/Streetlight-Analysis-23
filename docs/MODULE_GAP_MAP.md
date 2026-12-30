# Module gap map

What is left to build in each of the 19 modules, measured against SRS v0.35 (432 requirements). Checked on 30 December 2026 against branch `feat/next-modules`, which starts at `7079b6a` (v1.52.3, build 170). Batches 1 to 10 and 12 to 19 (GRV-FR-003, 007 to 009, 011, 012 and 014 to 030; WTR-FR-001, 003, 005 to 014, 017, 019, 021 to 031 and 034; PTX-FR-001 to 003, 006, 008, 009, 011 to 016, 018, 022, 026, 027, 031, 032 and 034 to 037; FIN-FR-001, 015, 024 and 027; BPM-FR-002, 004 to 022 and 024; FNC-FR-003 to 009, 011, 013 and 015 to 017; TRL-FR-002, 007, 009, 011, 016, 018 to 021 and 023; and all of UCH, TPL and INV) have been built since and are counted here.

## 1. Summary

Of the 401 requirements checked, 206 are built, 49 are partly built and 146 are missing. Document Management (31 requirements) is left out, as agreed.

How to read the marks:

- **Built:** the process works from start to finish in the code. Outside services that are not connected yet (payment gateway, SMS, eSign, DigiLocker, and the document store) run as stand-ins and do not count against it.
- **Partly:** the main path works, but something the SRS asks for is absent.
- **Missing:** no working code. A label or an empty field does not count.
- **Size of what is left:** small is a few endpoints and a change to a screen; medium is a full process with its own tables and screens; large is several linked processes or an outside system.
- **Depends on:** taken from the SRS interface list. An asterisk (*) marks a module with no code yet.

The marks come from reading the code, tables, screens and tests.

| Module | Phase | Build dates in the plan | Planned effort (person-days) | Requirements | Built | Partly | Missing |
|---|---|---|---|---|---|---|---|
| PTX Property Tax | 1 | 2026-11-30 to 2027-04-19 | 453 | 38 | 32 | 6 | 0 |
| WTR Water, Sewerage and Utility Billing | 1 | 2026-11-30 to 2027-04-19 | 398 | 35 | 29 | 4 | 2 |
| GRV Grievance and RTI | 1 | 2026-11-30 to 2027-04-19 | 333 | 30 | 18 | 8 | 4 |
| FIN Finance and Accounting | 1 | 2026-11-30 to 2027-04-19 | 313 | 30 | 27 | 3 | 0 |
| DMS Document Management | 1 | 2026-11-30 to 2027-04-19 | 330 | 31 | left out |  |  |
| TRL Trade Licences | 2 | 2027-03-04 to 2027-08-17 | 314 | 26 | 25 | 1 | 0 |
| UCH User Charges | 2 | 2027-03-04 to 2027-08-17 | 274 | 22 | 15 | 7 | 0 |
| BPM Building Permissions | 2 | 2027-03-04 to 2027-08-17 | 335 | 25 | 18 | 5 | 2 |
| TPL Town Planning | 2 | 2027-03-04 to 2027-08-17 | 288 | 24 | 16 | 8 | 0 |
| FNC Fire NOC | 2 | 2027-03-04 to 2027-08-17 | 212 | 18 | 14 | 2 | 2 |
| SWM Solid Waste | 3 | 2027-07-06 to 2027-12-17 | 203 | 19 | 0 | 0 | 19 |
| ENG Engineering Projects | 3 | 2027-07-06 to 2027-12-17 | 213 | 21 | 0 | 0 | 21 |
| SLM Street Lights | 3 | 2027-07-06 to 2027-12-17 | 137 | 13 | 0 | 0 | 13 |
| PRK Parks and Horticulture | 3 | 2027-07-06 to 2027-12-17 | 190 | 18 | 0 | 0 | 18 |
| INV Inventory and Stores | 3 | 2027-07-06 to 2027-12-17 | 147 | 17 | 12 | 5 | 0 |
| HRM Payroll and HR | 4 | 2027-11-05 to 2028-04-19 | 201 | 19 | 0 | 0 | 19 |
| MPM Municipal Property | 4 | 2027-11-05 to 2028-04-19 | 171 | 15 | 0 | 0 | 15 |
| LGL Legal Cases | 4 | 2027-11-05 to 2028-04-19 | 161 | 17 | 0 | 0 | 17 |
| GSC Government Schemes | 4 | 2027-11-05 to 2028-04-19 | 166 | 14 | 0 | 0 | 14 |
| **Total** | | | | **432** | **206** | **49** | **146** |

## 2. What to know before choosing the order

### 2.1 Process names differ between documents

The four documents list the same process codes with different meanings.

| Document | Compared with the SRS |
|---|---|
| `docs/MODULE_COMPONENTS_CATALOGUE.md` | All 415 process names match the SRS. It can be used as it is. |
| `docs/PHASE.md` | Only 39 of 415 match. Its 28 extra entries are platform administration, which the SRS does not number this way. |
| `Urban Phase Wise Roadmap.pdf` | Same names as `docs/PHASE.md`, so the same differences. |

Names that differ from the SRS in `docs/PHASE.md` and the roadmap: PTX 3 of 33, WTR 24 of 32, BPM 21 of 22, and all of GRV, FIN, TRL, UCH, SWM, HRM, DMS, ENG, SLM, TPL, PRK, MPM, LGL, INV, FNC and GSC.

The code is mixed too. Grievance comments use the PHASE.md numbers; Finance, Trade Licences and Fire NOC use the SRS numbers; Property Tax and Water use older numbers (PT-xx and WB-xx). This map uses SRS numbers only.

### 2.2 The Grievance list in the brief, translated

"G04, G05, G18, G19 and G27 to G30 are missing" is right in PHASE.md numbers. In SRS numbers it means this:

| Code | Name in PHASE.md | Where the SRS has it | State |
|---|---|---|---|
| G04 | WhatsApp assistant | GRV-FR-001 | Partly: the portal and its assistant are built, WhatsApp is not |
| G05 | Swachhata and state platforms | GRV-FR-005, GRV-FR-006 | Missing |
| G18 | Call centre console and IVRS | GRV-FR-002 | Partly: staff can log a call |
| G19 | Bulk notices and ward broadcasts | Not a requirement in the SRS | Not counted |
| G27 | Ward committee and councillor review | Closest is GRV-FR-008 (referrals) | Built: referrals and status letters |
| G28 | Time-limit report for the Commissioner | GRV-FR-029 | Built |
| G29 | Repeat-problem hotspots | GRV-FR-028 | Partly |
| G30 | Citizen happiness index | GRV-FR-030 | Partly |

The SRS also asks for things that list does not show: grievance day, QR codes, scored audits, status queries, a knowledge base, surveys, third-party notices and RTI returns.

### 2.3 Water items in the brief that the SRS places elsewhere

- **Rainwater harvesting** is BPM-FR-020 in Building Permissions. Water only receives the result.
- **Sewage treatment plants (STP)** and **pipeline maintenance** are PHASE.md names. The SRS has no separate Water requirement for a plant. The closest are WTR-FR-023 (leaks on the network), WTR-FR-027 (desludging and disposal) and WTR-FR-029 (field repair).

### 2.4 Waiting for a later module is allowed

The SRS says what to do until a later module exists, so most gaps do not have to wait:

- **Legal (Phase 4):** petitions, show-cause notices and hearings are tracked inside each module and moved to Legal later.
- **HR (Phase 4):** duty rosters are loaded from Excel each week.
- **The road register (Phase 3):** Town Planning keeps the road lines and widths, and the City Map shows them, until Engineering has its register.
- **Parks (Phase 3):** park availability is kept in the User Charges booking calendar.
- **Workers (Phase 4):** Stores keeps its own list for safety gear and tools until Payroll and HR has one.
- **Government Schemes (Phase 4):** concessions are entered by hand with proof.

### 2.5 Needs access or a contract from outside

These can be built only as far as a stand-in until someone provides access: WhatsApp and call centre telephony (GRV-FR-001, 002), a social media listening tool (GRV-FR-004), Swachhata (GRV-FR-005), Prajavani and CPGRAMS (GRV-FR-006), the state property, water and building systems (PTX-FR-003, WTR-FR-033, BPM-FR-001), the state RERA portal (BPM-FR-007, a stand-in today), PFMS and digital signatures (FIN-FR-013), the e-invoice portal (FIN-FR-019), the national platform for city accounts (FIN-FR-027), satellite images (TPL-FR-006, and BPM-FR-013, where a survey file is loaded instead), the national telecom portal (TPL-FR-018), the GeM buying portal (INV-FR-005), and a platform elevation service (PTX-FR-038, WTR-FR-035, BPM-FR-023, FNC-FR-018, TPL-FR-024).

### 2.6 Would need a change to an existing table

No existing table will be changed without your agreement.

- **RTI fees and Building Permission fees and penalties are stored as floating-point numbers** (`grv_rti_applications`, `bpm_applications`). Correcting that means changing the column type. New work uses exact decimals, and the money books of Building Permissions now do too, but these columns stay as they are until you decide.
- Everything in Stage A below looks possible with new tables only.

## 3. Module by module

### 3.1 PTX Property Tax

Phase 1. Plan: build 2026-11-30 to 2027-04-19, go-live 2027-04-22.

32 built, 6 partly built, 0 missing.

Tests: five files: the main walk, disputes and notices, parcels, rules, and the sample data. Everything that can be built here is done. What is left waits for a live state connection, an elevation service, or a module with no code yet (Document Management, Legal Cases, Government Schemes).

**Built:** 001 Parcel, building and unit IDs (parcel, building and unit numbers, with a provisional parcel number until the ULPIN is known, the state number and every old number); 002 Start assessment from an occupancy certificate (each certificate arrives from Building Permissions. The assessment opens by itself, or an officer adds what is missing); 004 Survey footprints against assessments (tax-gap map, footprint checks and field surveys); 005 Correct non-tax data (with history and audit); 006 Tax calculation (annual rental, unit area and capital value methods, with road, corner and zone factors. Which method applies is a rate table choice); 007 New assessment with special notice; 008 Self-assessment (an under-declaration penalty needs a show-cause notice first); 009 Apartments (the builder is taxed for unsold flats, and each flat gets its own number when its deed is recorded); 010 Vacant land tax; 011 Reassessment (trade licences on homes are listed for the officer to act on); 012 General revision of rates (with limits on the rise and fall, and a preview by ward before approval); 013 Back-assessment (after a show-cause notice); 014 Setback deviation penalty (after a show-cause notice. Each case goes to Town Planning and its answer comes back by itself); 016 Mutation from registration deeds (a certain match changes the owner by itself and the rest go to an officer. Deeds arrive through a stand-in); 017 Mutation by application; 018 Split and merge properties (the plot is cut or joined on the map, and the areas and arrears follow); 019 Demolition and closing; 020 Demand each half-year (posts to Finance); 021 Bill corrections with approval; 022 Bills and reminders by SMS, WhatsApp, email (in the citizen's chosen language and channel, through a stand-in sender); 023 Collection and early-payment rebate (gateway and BBPS are stand-ins); 024 Cheque bounce, cancellation, refund; 025 Daily reconciliation; 028 One-time settlement and waivers; 029 Write-off and remission; 030 No-dues and assessment certificates (eSign and DigiLocker wait for outside services); 031 Complaints from Grievance (grievance hands over tax complaints with the property number; the action taken goes back, or the complaint does); 032 DCB, efficiency and heat maps (includes the assessments-added and growth reports); 034 Usage segments within a unit (part uses with their own dates, trade licence, bill line and end, and towers and hoardings on the roof); 035 Road and location factors from the map (road, width, corner, frontage and distance to a main road come from the city map. Officers can overrule them with a reason, and properties to revise are listed); 036 Self-declared PG, hostel and homestay use (checked against trade licences and room listings. User Charges uses it. Water is sent an event it does not use yet); 037 Rainwater harvesting rebate or penalty (the certificate is recorded by an officer until Building Permissions issues it).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| PTX-FR-003 | State property tax platform sync | Partly | Must | Medium | Import, export and the ward totals check before cut-over, signed by a second officer, all work. The live state connection waits for access. | outside access (2.5) |
| PTX-FR-015 | Exemptions and concessions | Partly | Should | Small | Validity, reminders and combination rules work. Scheme concessions are entered by hand until Government Schemes is built. | needs GSC* |
| PTX-FR-026 | Objection, revision petition, appeal | Partly | Must | Small | Every dispute is on one register with hearings, stays and orders, and disputed amounts are held out of recovery. Moves to Legal Cases when that is built. | needs DMS*, LGL* |
| PTX-FR-027 | Interest, arrears and recovery ladder | Partly | Must | Small | A show-cause notice and hearing come before each penalty, distraint, attachment or sealing. Cases move to Legal Cases when that is built. | needs LGL* |
| PTX-FR-033 | Property dossier in Document Management | Partly | Must | Large | Documents are kept in the module. Waits for the DMS upgrade. | needs DMS* |
| PTX-FR-038 | Floors detected from elevation data | Partly | Should | Medium | Floors seen can be loaded and compared. No platform elevation service to compute them. | needs TPL; outside access (2.5) |

### 3.2 WTR Water, Sewerage and Utility Billing

Phase 1. Plan: build 2026-11-30 to 2027-04-19, go-live 2027-04-22.

29 built, 4 partly built, 2 missing.

Tests: three files. Billing, collection and day-to-day operations are complete: service calls, network, supply times, losses, quality, tankers and desludging. What is left is mainly sewerage and changes to a connection.

**Built:** 001 Connection register (water and sewer connections, each with its pressure zone, DMA and sewer area); 002 New connection; 003 Sewerage (UGD) connections and charges (sewer areas on the map, joining the sewer, notices to join, and the sewer charge on the bill); 004 Regularise unauthorised connections; 005 Bulk apartment connections with sub-meters (one bulk meter, with the common use shared among the flats); 006 Temporary connections with expiry; 007 Holder change from Property Tax (a mutation in Property Tax puts the new owner on the connection); 008 Category change (including part of the premises used for business); 009 Pipe size, shifting, conversion, temporary disconnection; 011 Meter register (who owns the meter, its warranty and its tests are kept); 012 Meter reading in the field (with the bill printed and paid at the door); 014 Tariffs (with sewer charges and the concession for poor households); 015 Bill generation (posts to Finance); 016 Bill corrections with approval; 017 Bills and reminders (sent through a stand-in sender. One bill with property tax can be switched on); 018 Collection (gateway and BBPS are stand-ins); 019 Disconnection for arrears (after a show-cause notice and a hearing); 020 Permanent closure and deposit refund; 021 Settlement, write-off, refund (with one-time settlement schemes the Commissioner approves); 022 Water balance and NRW by zone and DMA (monthly balance from bulk meters, billing and unbilled use. Readings are typed in: no live SCADA feed); 023 Leaks, bursts and illegal connections (logged on the pipe network, with drives to find them); 024 Water quality samples (a failed sample opens an incident and alerts the people served. The limits are defaults the city must confirm); 025 Supply schedules and planned shutdowns; 026 Tanker bookings (free during an incident. The vehicle position comes from the driver's phone); 027 Septic tank desludging and sewer jetting (each load has a manifest, closed at the treatment plant); 028 Service requests from Grievance (kinds of call with urgency and time limits; the consumer is identified, duplicates are joined and emergencies flagged); 030 Area incidents with updates to consumers (by ward, zone or DMA); 031 Dashboards; 034 Fire hydrant register for Fire NOC.

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| WTR-FR-010 | Road-cutting permission | Partly | Must | Small | Permission, the charge and the repair of the road are followed here. Engineering does the repair itself when it is built. | feeds ENG* |
| WTR-FR-013 | Faulty, stopped or tampered meters | Partly | Must | Small | Average billing, and a show-cause notice and hearing for tampering. Moves to Legal Cases when that is built. | needs LGL* |
| WTR-FR-029 | Dispatch to the crew on duty | Partly | Must | Small | Goes to the crew on duty by ward and skill; materials, road cutting, photo, place and citizen confirmation are recorded. Material is asked for from the job and comes from the stores. Duty rosters wait for Payroll and HR, and road repair orders for Engineering. | needs HRM*; feeds INV, ENG* |
| WTR-FR-032 | Documents in Document Management | Partly | Must | Medium | Kept in the module. Waits for the DMS upgrade. | needs DMS* |
| WTR-FR-033 | State water platform sync | Missing | Should | Large | Nothing yet. | outside access (2.5) |
| WTR-FR-035 | Elevation for network design | Missing | Should | Large | Needs a platform elevation service. | outside access (2.5) |

### 3.3 GRV Grievance and RTI

Phase 1. Plan: build 2026-11-30 to 2027-04-19, go-live 2027-04-22.

18 built, 8 partly built, 4 missing.

Tests: seven files: grievances, taking a complaint in, handing it to Water or Property Tax, closing one, RTI, deadlines with RTI duties, and insight for the Commissioner. The complaint and RTI paths both work from start to finish; what is left is outside connections and links to other modules.

**Built:** 003 Walk-in and grievance day (written petitions with the scan, hearings by turn, and action-taken reports a senior officer accepts or sends back. Scans are kept in this module, not yet in Document Management); 007 QR codes on assets (things are added by hand until their own modules exist); 008 Referrals from public representatives (a register, a separate list and status letters. Letters are printed or sent by staff); 009 Categories and rules (sub-categories, sort of request, owning module, time limit, escalation and proof for each kind); 010 Duplicates and clubbing (by category, distance and days, and by the thing whose code was scanned); 012 Transfer, reassign, reject with reason; 015 Time limits and escalation (reminders before a deadline, and services-guarantee limits and penalties once a law is set); 016 Resolution with evidence (before and after photos with place and time; closing is blocked outside the set distance); 017 Citizen confirmation and rating (three levels); 018 Reopening (goes to a higher level; repeats are flagged); 019 Verification audits (a random sample each month, by call or visit, scored by officer, ward and kind of complaint); 020 RTI application (applications from the state portal are typed in by staff with their portal number; there is no live connection); 021 RTI routing and third-party notice; 024 Disclosures and RTI returns; 025 Status queries across modules (dues, applications and complaints in the modules that exist. Water supply times and garbage collection times have no module data yet); 026 Knowledge base, FAQs and chatbot (on the portal, in English and Telugu. The WhatsApp side is in 001); 027 Suggestions and surveys; 029 Good governance dashboard (missed garbage collection, Swachhata and social media show as not connected).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| GRV-FR-001 | Portal, app and WhatsApp chatbot | Partly | Must | Large | Portal with category, photo, GPS, English and Telugu, a scan of a thing's code, and an assistant. No WhatsApp chatbot, which needs WhatsApp's access. | needs DMS*; outside access (2.5) |
| GRV-FR-002 | Call centre and IVRS | Partly | Must | Large | Staff can log a phone complaint. No agent screen with the caller's tickets, dues and applications; no recording or call-backs. | needs all modules; outside access (2.5) |
| GRV-FR-004 | Social media | Missing | Must | Large | Only a channel label. Needs a listening tool. | outside access (2.5) |
| GRV-FR-005 | Swachhata app | Missing | Must | Large | Needs central government access. | outside access (2.5) |
| GRV-FR-006 | State and national portals (Prajavani, CPGRAMS) | Missing | Should | Medium | Needs their access. | outside access (2.5) |
| GRV-FR-011 | Automatic routing | Partly | Must | Small | Water and Property Tax complaints go to that module's own queue and officer. Solid Waste, Street Lights and Engineering have no code to receive theirs yet. | needs the owning modules, TPL |
| GRV-FR-013 | Solid Waste linkage | Missing | Must | Medium | Nothing yet. | needs SWM* |
| GRV-FR-014 | Utility call-for-service and area incidents | Partly | Must | Small | Works with Water: hand-over, progress to the citizen, and known area problems shown to staff and citizens. Street Lights joins when it is built. | needs the owning modules |
| GRV-FR-022 | RTI reply | Partly | Must | Small | Reply, grounds for refusal, copy fee, deemed refusal and questions to departments work. Documents are not fetched from Document Management, which waits for the DMS upgrade. | needs all modules, DMS* |
| GRV-FR-023 | RTI appeals | Partly | Must | Small | First and second appeals, hearings and penalties work. Not linked to Legal Cases, which has no code yet. | needs LGL* |
| GRV-FR-028 | Hotspots and preventive work | Partly | Should | Small | Hotspots, the map and preventive orders work. The orders stay in Grievance until Solid Waste, Engineering and Street Lights have work orders. | needs the owning modules, TPL |
| GRV-FR-030 | Citizen Happiness Index | Partly | Must | Small | The index, its weights and the one-page view work. Social media sentiment waits for 004. | needs all modules |

### 3.4 FIN Finance and Accounting

Phase 1. Plan: build 2026-11-30 to 2027-04-19, go-live 2027-04-22.

27 built, 3 partly built, 0 missing.

Tests: ten files. This is the most complete module. What is left is only outside connections: digital signatures and PFMS, the e-invoice portal, and the national platform for accounts.

**Built:** 001 Chart of accounts (account, function and fund, with functionary and ward by rule. Zone offices keep their own accounts, put together for the city. Every module can read its account codes); 002 Funds and bank accounts; 003 Vendor master; 004 Budget; 005 Budget control and commitments; 006 Grants and utilisation certificates; 007 Automatic journals from modules (property Tax, Water, Trade Licences and User Charges. Building Permission and Fire NOC fees are counted under those modules); 008 Receipt realisation; 009 Deposits; 010 Daily remittance; 011 Bills and pre-audit; 012 Statutory deductions; 014 Advances and imprest; 015 Payroll posting (pension and leave dues are valued, set aside and paid. Payroll arrives as a file, and the payment confirmation goes back as one, until Payroll & HR is built); 016 Fixed assets (the link to Municipal Property waits for that module); 017 Borrowings and investments; 018 Stock value (receipts, issues, counts and disposals arrive from Stores by themselves. A city without Stores can load a file); 020 GST TDS; 021 GST returns (exported as files); 022 Bank reconciliation (statements are loaded from a file); 023 Month end; 024 Year end (each office's result is shown, and what the offices owe each other cancels out); 025 Financial statements; 026 Audit; 028 Credit rating pack; 029 Municipal bonds; 030 Dashboards and Financial Health Index.

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| FIN-FR-013 | Payments | Partly | Must | Large | Two-person approval and a bank file work. No digital signature or PFMS. | outside access (2.5) |
| FIN-FR-019 | GST set-up and invoices | Partly | Must | Medium | Invoices and tax posting work. No e-invoice portal. | needs PTX, WTR, TRL, UCH, SWM*, MPM*, BPM, TPL, FNC; outside access (2.5) |
| FIN-FR-027 | Publication of accounts | Partly | Must | Small | Public page works. The national file is made and checked, and each sending and answer is recorded. The platform itself is not connected. | outside access (2.5) |

### 3.5 TRL Trade Licences

Phase 2. Plan: build 2027-03-04 to 2027-08-17, go-live 2027-08-20.

25 built, 1 partly built, 0 missing.

Tests: seventeen files. Property Tax, User Charges, Water, Fire NOC and Finance are told about each licence. What is left is a live connection to the Udyam and startup registers and to the state single window. Fees and GST rates are samples.

**Built:** 001 New trade licence; 002 Part-of-a-building licence (for an ATM, kiosk, tower, roof hoarding or one-room office. Property Tax opens, changes and ends the matching part of the building by itself; a floor that is missing waits for the officer); 003 Temporary licence; 004 PG, hostel and homestay licence; 005 Fee matrix; 006 Rebates and penalties; 007 Renewal (reminders 60, 30 and 7 days before. A low-risk licence renews by itself if the trader agrees, or is paid for up to 3 years together. The Commissioner sets both); 008 Change of trade, area or owner; 009 Moving premises (property Tax ends the old part of the building and opens the new one); 010 Suspend or cancel after a hearing (heard inside the module until Legal exists); 011 Closing a licence (ends the part in Property Tax and the waste account in User Charges, and pays back years paid ahead); 012 Monthly verification drive; 013 Unlicensed trades; 014 Risk-based inspections; 015 Revision petitions (heard inside the module until Legal exists); 016 Fire NOC check (the number is checked against the Fire NOC register when a licence is applied for, issued or renewed. One the register does not have is marked to be matched with the copy); 017 Food, pollution and shop registrations; 018 Establishment register for other modules (property Tax, User Charges, Water and Fire NOC are told of each licence issued, changed or ended. One that could not be told is tried again at night. Water lists trades still billed as homes); 019 Fee collection (online and at the counter, with GST on towers and roof hoardings, posted to Finance. The rates are samples); 021 Vendor survey and Vending Committee (a count in the street with photo and place, meetings with a quorum, decisions with reasons, a published charter, and social audits followed until each finding is closed); 022 Vending zones and lottery; 023 Certificates of vending (with a nominee, passed on when the vendor can no longer trade, and renewed on payment once waste charges are clear); 024 Food trucks and night markets; 025 Fines, seizures and disputes; 026 Dashboards.

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| TRL-FR-020 | Industries, MSMEs and startups | Partly | Must | Small | Five kinds of enterprise with their concessions, pollution consent and hazardous waste numbers. The officer looks each registration number up by hand, and applications and status go to the state single window by file. What is left is the live connection to both. | feeds PTX, UCH, SWM*, FNC; outside access (2.5) |

### 3.6 UCH User Charges

Phase 2. Plan: build 2027-03-04 to 2027-08-17, go-live 2027-08-20.

15 built, 7 partly built, 0 missing.

Tests: six files. Accounts, rates, bills, collection, fines, bookings, parking, road permits and vending fees all work from start to finish. Every list downloads and prints, and every record shows what happened to it. What is left is handing work to modules that have no code yet: Solid Waste, Street Lights, Engineering, Legal Cases, Government Schemes and Document Management.

**Built:** 001 Users created from Property Tax and Trade Licences (an account opens as soon as the property or licence is approved, and closes when it ends. A nightly check catches anything missed); 002 Bulk waste generators; 003 Categories and rates; 004 Charge set-up (flat, slab, area, bed, room or weight, with the Council resolution and the Commissioner's approval); 006 Demand and posting to Finance; 007 Combined bill (one bill shows property tax, water and waste for the unit. The city can switch it off); 008 Collection (counter, doorstep and online, with the day closed and checked. A live gateway is not connected); 009 Spot fines; 014 Write-off and refund; 015 PG and hostel categories from self-declarations (differences with licences are listed for a visit); 016 Street vending fees (with daily collection. Dues hold back the vending certificate); 017 Booking of parks and grounds (with deposit, police permission, the check afterwards and monthly passes. A booking warns of a road event or dug-up road nearby); 018 Parking (places on the map, prices, tickets, passes, fines, contractors' returns and leases. A printed QR label at the city's own places opens the place to pay. FASTag is recorded, not read live); 021 Industrial and commercial waste; 022 Dashboards (home, a report that prints, an activity record and the messages sent. The SRS also names a Health Officer, who has no sign-in; the Commissioner sees them now).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| UCH-FR-005 | Billing linked to waste collection | Partly | Should | Small | Days missed come off the next bill. Staff enter them or load a file until Solid Waste is built. | needs SWM* |
| UCH-FR-010 | Event and construction waste charges | Partly | Should | Small | Charged and given a pickup day. The pickup is followed here until Solid Waste is built. | needs SWM* |
| UCH-FR-011 | Reminders and recovery | Partly | Must | Small | Reminders and notices go out in steps. Cases are followed here until Legal Cases is built. | feeds LGL* |
| UCH-FR-012 | Exemptions | Partly | Should | Small | Given with proof and an end date. Checked by hand until Government Schemes is built. | nothing else |
| UCH-FR-013 | Disputes | Partly | Must | Small | Come from Grievance and go back with the answer. Appeals are followed here until Legal Cases is built. | needs GRV; feeds LGL* |
| UCH-FR-019 | Processions and use of roads | Partly | Must | Small | Route on the map, clashes, departments' agreement, standing permits and the check afterwards. NOC numbers are typed in. Orders to sanitation, lighting and engineering are followed here until those modules are built. | feeds WTR, SWM*, ENG*, SLM*, FIN |
| UCH-FR-020 | Documents, deposits and legal cases | Partly | Must | Small | Deposits are held as a liability in Finance. Papers and cases stay here until Document Management and Legal Cases are ready. | needs DMS*, LGL*; feeds FIN |

### 3.7 SWM Solid Waste

Phase 3. Plan: build 2027-07-06 to 2027-12-17, go-live 2027-12-22.

0 built, 0 partly built, 19 missing.

No code. Trade and property registers it needs already exist; vehicles and rosters need outside data.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| SWM-FR-001 | Generator register | Must | Medium | needs PTX, TRL |
| SWM-FR-002 | Segregation record | Must | Medium | feeds UCH |
| SWM-FR-003 | Door-to-door collection | Must | Large | feeds UCH |
| SWM-FR-004 | Transfer stations, bins and dumping points | Must | Medium | needs TPL |
| SWM-FR-005 | Street sweeping beats | Must | Medium | needs HRM* |
| SWM-FR-006 | Vehicles and routes | Must | Large | needs HRM*, ENG* |
| SWM-FR-007 | Processing plants | Must | Medium | feeds FIN |
| SWM-FR-008 | Landfill and old dumpsites | Must | Medium | nothing else |
| SWM-FR-009 | Construction waste | Must | Medium | needs ENG*, BPM |
| SWM-FR-010 | Special waste | Should | Medium | needs UCH |
| SWM-FR-011 | Public toilets | Must | Medium | nothing else |
| SWM-FR-012 | Sanitation service requests | Must | Medium | needs GRV; feeds UCH |
| SWM-FR-013 | Worker safety | Must | Medium | needs HRM*; feeds INV |
| SWM-FR-014 | Fines and enforcement | Must | Medium | needs LGL* |
| SWM-FR-015 | Swachh Survekshan reporting | Must | Large | needs GRV |
| SWM-FR-016 | Awareness campaigns | Should | Small | nothing else |
| SWM-FR-017 | Dashboards | Must | Medium | feeds GRV |
| SWM-FR-018 | Complaints from Grievance | Must | Small | needs GRV |
| SWM-FR-019 | Material requests to Stores | Should | Small | feeds INV |

### 3.8 HRM Payroll and HR

Phase 4. Plan: build 2027-11-05 to 2028-04-19, go-live 2028-04-24.

0 built, 0 partly built, 19 missing.

No code. Other modules load rosters from Excel until it exists.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| HRM-FR-001 | Organisation and posts | Must | Medium | nothing else |
| HRM-FR-002 | Employee master and service register | Must | Large | needs DMS* |
| HRM-FR-003 | Recruitment | Should | Medium | needs DMS* |
| HRM-FR-004 | Outsourced staff | Must | Medium | feeds FIN |
| HRM-FR-005 | Attendance and rosters | Must | Large | feeds WTR, SWM*, SLM*, PRK*, INV |
| HRM-FR-006 | Leave | Must | Medium | nothing else |
| HRM-FR-007 | Transfers and postings | Must | Medium | nothing else |
| HRM-FR-008 | Pay structure | Must | Medium | nothing else |
| HRM-FR-009 | Payroll | Must | Large | feeds FIN |
| HRM-FR-010 | Treasury bills | Should | Medium | feeds FIN |
| HRM-FR-011 | Statutory returns | Must | Large | feeds FIN |
| HRM-FR-012 | Loans | Should | Medium | feeds FIN |
| HRM-FR-013 | Promotions and appraisals | Should | Medium | nothing else |
| HRM-FR-014 | Discipline | Must | Medium | needs LGL* |
| HRM-FR-015 | Training | Could | Small | nothing else |
| HRM-FR-016 | Retirement and pension | Must | Large | feeds FIN |
| HRM-FR-017 | Employee self-service | Must | Medium | nothing else |
| HRM-FR-018 | Welfare | Should | Small | feeds WTR, SWM*, SLM*, PRK*, INV |
| HRM-FR-019 | Dashboards | Must | Medium | feeds GRV |

### 3.9 DMS Document Management

Phase 1. Plan: build 2026-11-30 to 2027-04-19, go-live 2027-04-22.

Left out of this work: it is a later upgrade. Its 31 requirements are not assessed. Until it exists, each module keeps its own uploads, which is why PTX-FR-033 and WTR-FR-032 stay partly built.

### 3.10 ENG Engineering Projects

Phase 3. Plan: build 2027-07-06 to 2027-12-17, go-live 2027-12-22.

0 built, 0 partly built, 21 missing.

No code. The road register (ENG-FR-016) is used by nine other modules.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| ENG-FR-001 | Works demand and programme | Must | Large | needs TPL; feeds FIN |
| ENG-FR-002 | Estimates from the schedule of rates | Must | Large | needs DMS* |
| ENG-FR-003 | Approval and sanction | Must | Medium | feeds FIN |
| ENG-FR-004 | Technical sanction | Must | Medium | nothing else |
| ENG-FR-005 | Tenders | Must | Large | nothing else |
| ENG-FR-006 | Agreement and site handover | Must | Medium | needs DMS* |
| ENG-FR-007 | Progress with photos | Must | Medium | needs DMS* |
| ENG-FR-008 | Measurement book | Must | Large | nothing else |
| ENG-FR-009 | Quality tests | Must | Medium | needs DMS* |
| ENG-FR-010 | Safety and environment | Should | Small | nothing else |
| ENG-FR-011 | Road-cutting permission | Must | Medium | needs WTR |
| ENG-FR-012 | Running bills | Must | Large | feeds FIN, INV |
| ENG-FR-013 | Price variation | Should | Medium | feeds FIN |
| ENG-FR-014 | Completion and defect period | Must | Medium | feeds MPM*, PTX, WTR, TRL, UCH, SWM*, BPM, SLM*, TPL, FNC, FIN |
| ENG-FR-015 | Contractor rating | Should | Medium | nothing else |
| ENG-FR-016 | Road register | Must | Large | feeds PTX, WTR, TRL, UCH, SWM*, BPM, SLM*, TPL, FNC |
| ENG-FR-017 | Storm water drains | Must | Large | needs GRV |
| ENG-FR-018 | Road and drain service requests | Must | Medium | needs GRV |
| ENG-FR-019 | Scheme progress | Must | Medium | feeds FIN |
| ENG-FR-020 | Dashboards | Must | Medium | feeds GRV |
| ENG-FR-021 | Construction waste reporting | Should | Small | feeds SWM* |

### 3.11 BPM Building Permissions

Phase 2. Plan: build 2027-03-04 to 2027-08-17, go-live 2027-08-20.

18 built, 5 partly built, 2 missing.

Tests: fifteen files, from the check of a plot to the occupancy certificate, with drawings, site visits, surveys from above, changes, rainwater, trees, waste and the reports. The path works from application to occupancy certificate, and Town Planning, Fire NOC, Finance, Property Tax and Water are connected. What is left is reading DWG files, and links to modules and outside systems that are not there yet. Fees and some rules are samples.

**Built:** 002 Check before applying (by land, survey or property number or a click on the map: the zone, uses, road widening, protected areas, heritage limits, rights (TDR), the largest building allowed and its fees. The application then starts from the answer); 003 Route by size, height and use; 004 Owner, documents and professional (the city's records are asked about the owner, the deed, the land number, the layout or LRS, and the professional's licence. Undertakings are signed with eSign. Anything that does not match is marked for the officer to check, not refused); 006 NOCs from other departments (all are asked at the same time, late ones are pushed up, and silence counts as a yes where the law says so. Fire NOC answers by itself; for the others an officer enters the answer until their portals are connected); 007 RERA (flagged by land and homes, sent on the day of the permit, and its number recorded before flats can be sold. The state's portal is a stand-in); 008 Site inspection (position, distance from the plot and photos, with a due date and a map of visits); 009 Fees, cess and mortgage (counter and online, receipts, day close, refunds, posting to Finance, and labour cess paid to the welfare board. The mortgage deed is kept here until Document Management is built); 012 Commencement and stages (start of work, plinth and roof, each with photos and position. The city's staff or an agency on its list inspects, by risk); 013 Deviation during construction (each stage visit is compared with the permit, and what is beyond the limit goes to Town Planning. A survey from above is loaded as a file, and an officer decides on each building found. Satellite images are not connected); 014 Revision, revalidation, transfer; 015 Occupancy certificate (completion notice, papers, final Fire NOC and inspection. Small deviations are charged and the rest go to Town Planning, the mortgage is freed, and the units go to Property Tax); 016 Partial occupancy certificate; 017 Green building incentives (a lower fee or more floor area, checked when the building is finished, and paid back if it was not built); 018 Public map and objections (permits and finished buildings on a public list and map, a QR check for every paper, and objections online); 019 Dashboards (by kind and stage, days to permit, permits by law, delay by department, certificates, deviations and money); 020 Rainwater harvesting certificate (from the design to the signed certificate, older buildings too, with a check before each monsoon. Property Tax and Water receive the result. Rainfall and sizes are samples); 021 Buffer and restricted zones (every plot placed on the map is checked against all of Town Planning's areas. A surveyed prohibited area stops the application, the NOC of each owning authority is asked for with the others, and encroachments go to Town Planning); 022 Tree survey and groundwater NOC (each tree with its place, leave to fell or move, a deposit and new planting. The groundwater NOC is given on the rainwater design).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| BPM-FR-001 | State system or full workflow | Partly | Must | Large | A full workflow in TS-bPASS style. No exchange with the state system. | outside access (2.5) |
| BPM-FR-005 | Automatic plan scrutiny | Partly | Must | Medium | A DXF drawing is measured and checked rule by rule, with a plan check report. What is measured takes the place of what was typed, for revised plans too. DWG files are not read: the applicant is told how to save one as DXF. | needs TPL |
| BPM-FR-010 | Permit and deemed approval | Partly | Must | Small | Permit, QR, deemed approval, public objections, later check, and cancellation sent to Town Planning all work. Only the blockchain step is absent. | needs DMS* |
| BPM-FR-011 | Shortfall, rejection, appeal | Partly | Must | Small | One request for everything missing, with the clock stopped until the reply, and an appeal decided by someone else. Appeals are followed here until Legal Cases is built. | feeds LGL* |
| BPM-FR-023 | Height from elevation data | Missing | Must | Large | Needs a platform elevation service. | feeds TPL; outside access (2.5) |
| BPM-FR-024 | Construction waste plan | Partly | Should | Small | Asked for, estimated and kept with the permit. It is marked as passed on, but Solid Waste has no code yet to receive it. | feeds SWM* |
| BPM-FR-025 | Scheme housing permissions | Missing | Should | Small | Nothing yet. | needs GSC* |

### 3.12 SLM Street Lights

Phase 3. Plan: build 2027-07-06 to 2027-12-17, go-live 2027-12-22.

0 built, 0 partly built, 13 missing.

No code.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| SLM-FR-001 | Pole and panel register | Must | Medium | needs TPL; feeds MPM* |
| SLM-FR-002 | Lighting standards | Should | Medium | needs ENG* |
| SLM-FR-003 | Fault tickets | Must | Medium | needs GRV, HRM* |
| SLM-FR-004 | Repair with photo at the pole | Must | Small | needs DMS*; feeds INV |
| SLM-FR-005 | Planned maintenance | Must | Medium | nothing else |
| SLM-FR-006 | Controllers (CCMS) | Should | Large | nothing else |
| SLM-FR-007 | Burning hours and dark spots | Must | Medium | nothing else |
| SLM-FR-008 | Energy check | Must | Medium | feeds FIN |
| SLM-FR-009 | Maintenance contracts | Must | Medium | nothing else |
| SLM-FR-010 | New light requests | Should | Small | nothing else |
| SLM-FR-011 | Shock and leakage emergencies | Must | Small | needs GRV |
| SLM-FR-012 | Dashboards | Must | Medium | feeds GRV |
| SLM-FR-013 | Service requests | Must | Small | needs GRV |

### 3.13 TPL Town Planning

Phase 2. Plan: build 2027-03-04 to 2027-08-17, go-live 2027-08-20.

16 built, 8 partly built, 0 missing.

Tests: thirteen files. Plans, rules, plot checks, applications, layouts, enforcement, road widening, development rights, hoardings and the public pages all work from start to finish. Building Permissions, Property Tax, Grievance, Finance and the City Map are connected. What is left waits for modules with no code yet (Engineering, Parks, Municipal Property, Legal Cases, Document Management), satellite images, an elevation service or the national telecom portal. Fees and some rules are samples.

**Built:** 001 Master plan and zoning layers (drafts, objections, approval and variations, each with its date. A file from the planning authority can be loaded, and the City Map follows the plan in force); 002 Development control rules (with a start date. The planner proposes a change and the Commissioner approves it. The figures are samples until the city gives its own); 003 Zoning check and land-use certificate (by map, land number, property or survey number. The certificate is signed and has a QR code); 004 Change of land use (from the fee to the Council, the state's decision and the new map); 007 Layout permission (runs in full here; there is no exchange with the state system); 008 Layout works and mortgage release; 010 Plots, streets and doors to Property Tax (opened there without retyping); 011 Layout regularisation (LRS) (applications come from the counter, the citizen or a file from the state portal); 012 Building regularisation (takes cases from Property Tax and sends the answer back by itself. The result is noted on the building permission); 016 Development charges (part of them can be paid with development rights. The rates are samples); 017 Advertisements and hoardings (sites, no-advertising zones, permissions, yearly fee with GST, removal and event banners); 019 Heritage and monuments; 020 Street naming and door numbers; 021 Public planning portal (six pages without sign-in, in English and Telugu); 022 Dashboards (home, and a report that prints); 023 Restricted and buffer zone catalogue (open applications are checked again when an area or a rule changes).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| TPL-FR-005 | Road widening | Partly | Must | Small | Line on the map, plots and land to give, notices, deeds, rights or money, and the new road on the map. Uses its own list of roads until Engineering's road register is built. | needs ENG* |
| TPL-FR-006 | Planning analytics | Partly | Should | Medium | Parks, schools and hospitals against the norms, density and building activity in each ward. No use of permitted floor area, and no land-use change from satellite images. | feeds PTX, WTR, GRV, TRL, UCH, SWM*, DMS*, ENG*, BPM, SLM*, PRK*, MPM*, FNC; outside access (2.5) |
| TPL-FR-009 | Open spaces to the city | Partly | Must | Small | Recorded by deed and shown on the map. Kept in a waiting list for Municipal Property and Parks until they are built, and the deed is kept here until Document Management is ready. | needs DMS*; feeds PRK*, MPM* |
| TPL-FR-013 | Unauthorised construction | Partly | Must | Small | Visits, notices in the legal order, sealing or demolition, and the cost recovered. Court cases and orders to Engineering and the police are followed here until Legal Cases and Engineering are built. | needs BPM, PTX, GRV, LGL* |
| TPL-FR-014 | Encroachments | Partly | Must | Small | Map, notices, removal drives and goods taken. Certified vendors go to the vending process. Court cases are followed here until Legal Cases is built. | needs GRV; feeds LGL* |
| TPL-FR-015 | Transferable development rights | Partly | Must | Small | Certificates and a ledger of issue, sale and use, which can never use more than was issued. Certificates carry a signature and a QR code; blockchain is not in this stack. | needs DMS*; feeds BPM |
| TPL-FR-018 | Telecom towers and cables | Partly | Should | Small | Checks, fees, restoration and the report to Property Tax work. Applications are typed in; the national portal is not connected. | feeds FIN, PTX; outside access (2.5) |
| TPL-FR-024 | Elevation, slope and flood zones | Partly | Must | Large | Low-lying and flood areas can be loaded as a layer. Slope, drainage, skyline and the 3D model need an elevation service. | feeds PTX, WTR, GRV, TRL, UCH, SWM*, DMS*, ENG*, BPM, SLM*, PRK*, MPM*, FNC; outside access (2.5) |

### 3.14 PRK Parks and Horticulture

Phase 3. Plan: build 2027-07-06 to 2027-12-17, go-live 2027-12-22.

0 built, 0 partly built, 18 missing.

No code.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| PRK-FR-001 | Park register | Must | Medium | needs TPL |
| PRK-FR-002 | Tree census | Must | Medium | needs TPL |
| PRK-FR-003 | Green cover from satellite | Should | Large | needs TPL |
| PRK-FR-004 | Plantation drives | Must | Medium | nothing else |
| PRK-FR-005 | Nursery stock | Should | Medium | nothing else |
| PRK-FR-006 | Avenue and forest projects | Should | Medium | nothing else |
| PRK-FR-007 | Green budget | Must | Medium | nothing else |
| PRK-FR-008 | Maintenance | Must | Medium | needs HRM*; feeds INV |
| PRK-FR-009 | Play equipment checks | Should | Small | nothing else |
| PRK-FR-010 | Availability, tickets and feedback | Must | Medium | feeds UCH |
| PRK-FR-011 | Park adoption | Should | Small | needs DMS* |
| PRK-FR-012 | Tree service requests | Must | Medium | needs GRV, HRM* |
| PRK-FR-013 | Tree cutting on private land | Must | Medium | nothing else |
| PRK-FR-014 | Pre-monsoon tree survey | Should | Small | nothing else |
| PRK-FR-015 | Compensatory plantation | Must | Medium | nothing else |
| PRK-FR-016 | Green waste and timber | Should | Small | feeds INV |
| PRK-FR-017 | Encroachments | Should | Small | needs GRV |
| PRK-FR-018 | Dashboards | Must | Medium | feeds GRV |

### 3.15 MPM Municipal Property

Phase 4. Plan: build 2027-11-05 to 2028-04-19, go-live 2028-04-24.

0 built, 0 partly built, 15 missing.

No code.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| MPM-FR-001 | Immovable asset register | Must | Medium | needs TPL, PTX, DMS* |
| MPM-FR-002 | Movable asset register | Must | Medium | nothing else |
| MPM-FR-003 | New assets and capitalisation | Must | Medium | needs ENG*, SLM*, TPL; feeds FIN |
| MPM-FR-004 | Land parcels | Must | Medium | needs LGL* |
| MPM-FR-005 | Yearly verification | Must | Medium | needs DMS* |
| MPM-FR-006 | Leases and auctions | Must | Large | needs DMS* |
| MPM-FR-007 | Rent | Must | Medium | needs FIN, LGL* |
| MPM-FR-008 | Halls and crematoria | Should | Medium | needs GRV; feeds UCH |
| MPM-FR-009 | Tower, hoarding and parking licences | Should | Small | feeds FIN |
| MPM-FR-010 | Monetisation and PPP | Could | Medium | nothing else |
| MPM-FR-011 | Encroachments | Must | Medium | needs GRV; feeds LGL* |
| MPM-FR-012 | Repairs and insurance | Should | Small | nothing else |
| MPM-FR-013 | Disposal | Must | Medium | feeds FIN |
| MPM-FR-014 | Land acquired | Should | Small | nothing else |
| MPM-FR-015 | Dashboards | Must | Medium | feeds GRV |

### 3.16 LGL Legal Cases

Phase 4. Plan: build 2027-11-05 to 2028-04-19, go-live 2028-04-24.

0 built, 0 partly built, 17 missing.

No code. Eleven modules send it cases, so it should be first in Phase 4.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| LGL-FR-001 | Case register | Must | Medium | needs PTX, WTR, GRV, TRL, UCH, SWM*, HRM*, BPM, TPL, MPM*, FNC, DMS* |
| LGL-FR-002 | eCourts sync | Must | Large | nothing else |
| LGL-FR-003 | Notices and opinions | Should | Small | needs DMS* |
| LGL-FR-004 | Counsel panel | Must | Medium | nothing else |
| LGL-FR-005 | Counters and remarks | Must | Medium | nothing else |
| LGL-FR-006 | Hearing calendar | Must | Medium | nothing else |
| LGL-FR-007 | Limitation clock | Must | Medium | nothing else |
| LGL-FR-008 | Orders and results to modules | Must | Medium | needs DMS*; feeds PTX, WTR, GRV, TRL, UCH, SWM*, HRM*, BPM, TPL, MPM*, FNC |
| LGL-FR-009 | Compliance and contempt | Must | Medium | nothing else |
| LGL-FR-010 | Appeal decisions | Must | Medium | nothing else |
| LGL-FR-011 | Stays | Must | Medium | feeds PTX, WTR, GRV, TRL, UCH, SWM*, HRM*, DMS*, BPM, TPL, MPM*, FNC |
| LGL-FR-012 | Advocate fees | Must | Medium | feeds FIN |
| LGL-FR-013 | Court payments | Must | Medium | feeds FIN |
| LGL-FR-014 | Settlement | Should | Small | nothing else |
| LGL-FR-015 | Prosecutions | Should | Small | nothing else |
| LGL-FR-016 | Dashboards | Must | Medium | feeds GRV |
| LGL-FR-017 | Commissioner's calendar | Must | Medium | needs DMS* |

### 3.17 INV Inventory and Stores

Phase 3. Plan: build 2027-07-06 to 2027-12-17, go-live 2027-12-22.

12 built, 5 partly built, 0 missing.

Tests: nine files. Finance and Water are connected. What is left waits for modules with no code yet, and for a live connection to GeM. Prices, approval limits, entitlements and expected fuel use are samples until the city gives its own.

`docs/PHASE.md` lists 17 different names for this module. Most are covered under another SRS number: gate pass and inspection (V06, V07) are INV-FR-007, issue and transfer (V08) are 008 and 009, return and repair (V09) are 008 and 016, scrap (V10) is 015, yearly check (V12) is 013, valuation (V13) is 010, delivery performance (V15) is 006 and the Finance link (V16) is 007 and 010. Emergency buying and a disaster stockpile (V14) are not in the SRS as a requirement. Safety gear, tools and expiry (012, 014, 016) are in the SRS but not in that list.

**Built:** 001 Item catalogue (code, unit, kind, consumable or asset, shelf life, hazardous and GeM category, one at a time or from a file); 002 Stores and labels (central, zonal, ward and site stores with shelves. QR labels are printed, and the phone's camera opens the item, shelf or tool); 003 Stock levels and purchase plan (levels from real use and delivery time, ranking by money and by need, and the year's plan by department and budget head); 006 Purchase orders (budget set aside in Finance, delivery dates followed, and the penalty for late goods worked out); 007 Goods receipt (inspected by someone else, with rejected, short and extra goods. Finance pays only when the order, the goods and the invoice agree); 009 Transfers (sent, on the way and received, with any shortage explained); 010 Stock value (average cost or first in first out, as the city chooses. Each issue is charged to its job and sent to Finance); 013 Stock checks (the yearly check and monthly counts by scan. The counter does not see the recorded figure, and approved differences go to Finance); 014 Expiry (a warning 60 days before, the earliest to expire given first, and expired stock locked away); 015 Disposal (the board's decision and value, sale by auction or to an authorised recycler, the money sent to Finance and the asset taken off its register. The auction's result is typed in); 016 Tools (who has each one, when it is due back, and recovery or waiver if it is lost); 017 Dashboards (home and a report for any period: value, what ran out, slow items, requests, routes, GeM share, fuel, checks and disposal).

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| INV-FR-004 | Requests from modules | Partly | Must | Small | Approved by value, then kept aside or sent to be bought. Water asks from the complaint it is working on and hears back. Solid Waste, Engineering, Street Lights and Parks have no code yet, so their staff ask on the Stores page with the job's number. | needs WTR, SWM*, ENG*, SLM*, PRK* |
| INV-FR-005 | Purchase route and GeM | Partly | Must | Medium | The route is proposed with its rule (limits of GFR 2017, July 2024, as settings), offers are compared, minutes kept, and a split purchase is pointed out. GeM has no live connection, so its order number is typed in. Papers are kept here until Document Management exists. | needs DMS*; outside access (2.5) |
| INV-FR-008 | Issue and return | Partly | Must | Small | Given and returned by scan, with an account of what lies at each work site. The account closes against the measured work once Engineering has its measurement book. | needs WTR, SWM*, ENG*, SLM*, PRK* |
| INV-FR-011 | Fuel | Partly | Should | Small | By card, coupon or the city's own tank, compared with the distance run, and unusual use is looked into. The distance comes from the tracked trips of Water's tankers; other vehicles use the meter reading until Solid Waste has vehicle tracking. | nothing else |
| INV-FR-012 | PPE and uniforms | Partly | Must | Small | What each kind of work is due, what was given and when the next falls due. Workers are kept here or loaded from a file until Payroll and HR is built. | nothing else |

### 3.18 FNC Fire NOC

Phase 2. Plan: build 2027-03-04 to 2027-08-17, go-live 2027-08-20.

14 built, 2 partly built, 2 missing.

Tests: five files, from an application to renewal, visits, audits, notices, sealing and fires; the Building Permissions NOC tests also walk it. Building Permissions, Trade Licences, Finance, Property Tax, Water and the City Map are connected. What is left is the state portal, live fire alarms, elevation data and the link to Legal Cases. Fees, days and limits are samples.

**Built:** 002 When a NOC is needed, and who issues it; 003 Provisional NOC (from a building permit or direct, with every block checked against the city's fire rules. The rules are samples based on NBC Part 4); 004 Final NOC; 005 Renewal (reminders 60, 30 and 7 days before and on the day after. A renewal comes with its test records, is decided within 7 days and runs on from the old end date. Regular visits are planned by risk); 006 NOC for establishments (for a floor or part of a building, with its Property Tax usage and beds. Trade Licences reads the register: a licence is not issued or renewed on a NOC that ended or was taken back. Trades that need one and have none are listed); 007 Inspection (a checklist for each use, with readings, a photo for whatever is missing, and the place. Another officer accepts the report); 008 Deficiencies (each missing measure has a deadline. The owner sends proof, it is looked at again, and the building's risk rating follows); 009 Third-party audits (a list of approved agencies, audits asked for by risk (every 6 months for hospitals and severe risk), and their reports followed until every measure is put right. The fire cell enters the report; agencies have no sign-in); 012 Event NOCs (a road permit records the NOC number, but does not check it here); 013 Fees and refunds; 014 NOC register with QR; 015 Fire-risk map (buildings by risk, high-rises, hospitals, schools and hazardous trades, with hydrants and their tested pressure, stations, time to reach and roads too narrow for an engine. Times are worked out from distance); 016 Fire incidents (entered by the fire cell and tied to the building, its property number and the NOC it had that day. A visit follows within 7 days, and a building with two fires in two years is marked for an audit); 017 Dashboards.

| ID | Requirement | State | Priority | Size of what is left | What is there and what is missing | Depends on |
|---|---|---|---|---|---|---|
| FNC-FR-001 | State portal or full workflow | Partly | Must | Large | Full workflow only. | outside access (2.5) |
| FNC-FR-010 | Fire systems monitoring (optional) | Missing | Could | Large | Nothing yet. | nothing else |
| FNC-FR-011 | Action on unsafe buildings | Partly | Must | Small | Notices in order, the next one locked until the days are over, closing orders, sealing with photo and place, and a public list. Requests to cut power or water and court cases are recorded by hand: Legal Cases has no code yet. The days are samples. | needs LGL* |
| FNC-FR-018 | Height and access from elevation data | Missing | Should | Large | Needs a platform elevation service. | outside access (2.5) |

### 3.19 GSC Government Schemes

Phase 4. Plan: build 2027-11-05 to 2028-04-19, go-live 2028-04-24.

0 built, 0 partly built, 14 missing.

No code.

| ID | Requirement | Priority | Size | Depends on |
|---|---|---|---|---|
| GSC-FR-001 | Scheme catalogue | Must | Medium | nothing else |
| GSC-FR-002 | Person and household register | Must | Large | needs PTX |
| GSC-FR-003 | Surveys | Should | Medium | nothing else |
| GSC-FR-004 | Applications and eligibility | Must | Medium | needs PTX, DMS* |
| GSC-FR-005 | Verification and lists | Must | Medium | needs DMS* |
| GSC-FR-006 | Housing | Must | Large | needs PTX; feeds BPM |
| GSC-FR-007 | Self-help groups and livelihoods | Should | Medium | nothing else |
| GSC-FR-008 | Household toilets | Should | Small | nothing else |
| GSC-FR-009 | Concessions to Property Tax and Water | Should | Small | feeds PTX, WTR |
| GSC-FR-010 | Direct benefit payments | Must | Large | feeds FIN |
| GSC-FR-011 | Fund tracking | Must | Medium | feeds FIN |
| GSC-FR-012 | Grievances and public lists | Must | Small | needs GRV |
| GSC-FR-013 | Household view | Should | Medium | nothing else |
| GSC-FR-014 | Dashboards | Must | Medium | feeds GRV |

## 4. Recommended build order

The order follows the plan's phases, and finishes partly built modules before starting new ones. Two things shape it:

- Phase 1 has the nearest date: build ends 2027-04-19 and go-live is 2027-04-22. Grievance and Water have the most Phase 1 work left.
- Work that needs outside access (section 2.5) is left to the end of its phase, so it does not hold up the rest.

### Stage A: finish Phase 1 (build ends 2027-04-19)

| Batch | Work | Requirements | Why here |
|---|---|---|---|
| 1 (built) | Grievance: closing a complaint properly | GRV-FR-012, 016, 017, 018, 019 | Small, needs nothing else, and gives the scores that batch 4 uses |
| 2 (built) | Grievance: deadlines and RTI | GRV-FR-015, 020, 021, 022, 023, 024 | Legal deadlines. The rest of 022 waits for Document Management, and of 023 for Legal Cases (Stage E) |
| 3 (built) | Grievance: intake and categories | GRV-FR-003, 007, 008, 009 | Referrals, grievance day, sub-categories and QR codes |
| 4 (built) | Grievance: insight for the Commissioner | GRV-FR-025, 026, 027, 028, 029, 030 | The happiness index needs the ratings, audits and surveys. The rest of 028 waits for the modules that do the work, and of 030 for a social media feed |
| 5 (built) | Grievance to Water and Property Tax | GRV-FR-011, 014; WTR-FR-028, 029, 030; PTX-FR-031 | One complaint, one place; area incidents. The rest of 011, 014 and 029 waits for modules that have no code yet, and 030 was finished in batch 6 |
| 6 (built) | Water operations | WTR-FR-001, 022, 023, 024, 025, 026, 027, 031, 034 | Zones first: schedules, incidents and NRW all rest on them |
| 7 (built) | Water connections and sewerage | WTR-FR-003, 005, 006, 007, 008, 009, 010, 011, 012, 013, 014, 017, 019, 021 | Sewerage first. The rest of 010 waits for Engineering and of 013 for Legal Cases |
| 8 (built) | Property Tax notices and rules | PTX-FR-008, 009, 011, 012, 013, 014, 015, 016, 022, 026, 027, 032, 037 | Most are legal safeguards. 014 was finished with Town Planning. The rest of 015, 026 and 027 waits for Government Schemes and Legal Cases |
| 9 (built) | Property Tax structure and map | PTX-FR-001, 002, 006, 018, 034, 035, 036, and the cut-over check of 003 | Trade Licences and User Charges use the result |
| 10 (built) | Finance remainder | FIN-FR-001, 015, 024, 027 | Offices with their own accounts, pension and leave, and the national file. The rest of 027 waits for access to the national platform |
| 11 | Outside connections, as access arrives | GRV-FR-001, 002, 004, 005, 006; PTX-FR-003, 038; WTR-FR-033, 035; FIN-FR-013, 019, 027 | Waits for section 2.5 |

### Stage B: finish the partly built Phase 2 modules (build ends 2027-08-17)

| Batch | Work | Requirements | Why here |
|---|---|---|---|
| 12 (built) | Building Permissions: tests and links | BPM-FR-006, 009, 010, 011, 015, 016; FNC-FR-003, 004, 013 | Fire NOC and Finance are connected. The rest of 010 is only the blockchain step, and of 011 waits for Legal Cases |
| 13 (built) | Building Permissions: the rest that stands alone | BPM-FR-004, 007, 008, 012, 014, 017, 018, 019, 020, 022, 024 | The rest of 024 waits for Solid Waste (Stage D) |
| 14 (built) | Fire NOC: inspections, audits and enforcement | FNC-FR-005, 006, 007, 008, 009, 011, 015, 016, 017 | The rest of 011 waits for Legal Cases |
| 15 (built) | Trade Licences: links and small gaps | TRL-FR-002, 007, 009, 011, 018, 019, 020, 021, 023 (016 was finished in batch 14) | The rest of 020 is only the live connection to outside registers (batch 20) |

### Stage C: new Phase 2 modules (build ends 2027-08-17)

| Batch | Work | Why here |
|---|---|---|
| 16 (built) | User Charges (UCH), all 22 requirements | What is left of 005, 010, 011, 012, 013, 019 and 020 is built with the module it waits for |
| 17 (built) | Town Planning (TPL): zoning rules, layers, zone check and buffer zones (001, 002, 003, 023) | Building Permissions uses these now |
| 18 (built) | Building Permissions parts that need Town Planning: BPM-FR-002, 005, 013, 021 | The rest of 005 is only reading DWG files, which needs a paid library or a converter |
| 19 (built) | Rest of Town Planning | What is left of TPL-FR-005, 009, 013, 014 is built with the module it waits for. TPL-FR-015 lacks only the blockchain step |
| 20 | Outside connections: BPM-FR-001, 023, 025; FNC-FR-001, 010, 018; TRL-FR-020; TPL-FR-006, 018, 024 | Waits for access. BPM-FR-025 waits for Government Schemes |

### Stage D: Phase 3 (build 2027-07-06 to 2027-12-17)

Inventory is built. Engineering is next (road register first), then Street Lights, Solid Waste and Parks. What is left of INV-FR-004, 008 and 011 is built with them, and of 012 with Payroll and HR (Stage E). The live connection of INV-FR-005 waits for access to GeM. GRV-FR-013 (Solid Waste linkage) and the last part of BPM-FR-024 (building waste plans) are built with Solid Waste.

### Stage E: Phase 4 (build 2027-11-05 to 2028-04-19)

Legal, then Payroll and HR, Municipal Property, Government Schemes.

PTX-FR-033, WTR-FR-032 and the last part of GRV-FR-022 wait for the Document Management upgrade. The last part of GRV-FR-023 is built with Legal.

### Next pick

Batches 1 to 10 and 12 to 19 are built, so Phase 1 is finished except for Document Management, its outside connections (batch 11) and the parts that wait for later modules. Phase 2 has only its outside connections left (batch 20). Phase 3 has begun: Inventory is built, and Engineering is next (Stage D).
