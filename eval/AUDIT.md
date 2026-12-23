# Task 08 AI audit

Question file SHA-256: `e815067771f9fff70318a9091a83d3ec695f9c6a862c3e35b00a9dd368a78322`

**Final labels:** 45 passed as written, 5 corrected, 0 unresolved uncertain cases. All 40 answerable and 10 abstention labels were retained. No evidence key or split assignment changed.

## Method and results

- The validator checked all 50 IDs, normalized questions, answerability flags and split counts. Every positive case had verbatim evidence in the file identified by its SHA-256. Every refusal had empty evidence.
- A separate deterministic check matched material answer claims to their source phrases for the 40 answerable cases. It checked calendar and threshold implications and ran targeted searches over all 16 files for each of the 10 absent details. The source review also inspected the relevant neighboring policies for answers expressed in different terms.
- An independent local `llama3.2:1b` judge answered all 50 questions without gold answers or flags. Positive batches received their relevant original files and the refusal batches received all 16 original files. Generation used temperature 0 and seed 42. Omitted IDs were retried independently. The first `llama3:latest` run stalled and supplied no verdicts.
- The blind judge disagreed on answerability for 12 cases (IF-003, IF-010, IF-019, IF-025, IF-027, IF-028, IF-030, IF-044, IF-047, IF-048, IF-049, IF-050). It also sometimes gave incomplete or inaccurate answers. Each discrepancy was adjudicated against the original policy, with the source rationale and raw judge response below. The resulting audit is AI-only.
- The final validator and all nine validator tests passed. Two fresh indexes built with the production ingestion service and Ollama `nomic-embed-text` each linked 16 SQL chunks to Chroma and resolved 44 evidence references. The full backend suite passed all 92 tests.

## Corrections

- **IF-005** Made the 30-minute scenario and the 25-minute taxi rule explicit.
- **IF-023** Asked how to file the purchase order, as the source specifies.
- **IF-036** Preserved the exception for someone else's reservation.
- **IF-044** Asked about approval roles without implying full access is granted immediately.
- **IF-045** Asked who requests an escort and from whom, matching the stated responsibility.

## Case results

| ID | Audit disposition | Expected label | Original-source adjudication | Blind judge |
| --- | --- | --- | --- | --- |
| IF-001 | Passed | Answer | The scheduled trip is under four hours. | Answerable. Standard class |
| IF-002 | Passed | Answer | Ordinary and Harbor Forum pre-tax caps differ. | Answerable. $165 per night before taxes (or $195 for the Harbor Forum) |
| IF-003 | Passed | Answer | $29 qualifies. Item, merchant and date are required fields, not facts the source must supply. | Unanswerable. Missing detail: merchant name |
| IF-004 | Passed | Answer | The 14-day clock starts on return. | Answerable. 14 calendar days |
| IF-005 | Corrected | Answer | The shuttle wait exceeds the documented threshold; the claim records its next arrival. | Answerable. 25 minutes |
| IF-006 | Passed | Answer | Home is the closer permitted starting point. | Answerable. Home is closer to the event than the regular office. The claim must start at the employee's regular office or the employee's home, whichever is closer to the event. |
| IF-007 | Passed | Answer | The order sits exactly on the three-quote threshold. | Answerable. The purchase order totals $10,000 before sales tax, including delivery. Two written quotes are required. |
| IF-008 | Passed | Answer | The on-call operations lead approves. The record is due at noon on the next business day. | Answerable. Finance approval is required, and the record is due within 24 hours of the purchase order being issued. |
| IF-009 | Passed | Answer | Vendor Operations receives the form and collects payment details through the portal. | Answerable. The supplier sets up the form, and the buyer collects the bank details. |
| IF-010 | Passed | Answer | The first-time supplier rule applies at any deposit size. | Unanswerable. Finance approval is not required for a 10% deposit, but Finance approval is required for a first-time supplier. |
| IF-011 | Passed | Answer | Only received quantities are recorded; the balance stays open. | Answerable. The supplier should book the remaining quantities and leave the part that was sent open until the supplier delivers it or the buyer cancels it. |
| IF-012 | Passed | Answer | The retention period is 18 months after closure. | Answerable. Written quotes stay in the Purchasing Register for 18 months after the order closes. |
| IF-013 | Passed | Answer | The host meets the visitor at east reception. | Answerable. The east reception desk, and the host must meet them there. |
| IF-014 | Passed | Answer | Wednesday at 8 p.m. is after the weekday cutoff for the south staff entrance. | Answerable. The east reception desk, and the host must meet them there. |
| IF-015 | Passed | Answer | Orange returns are due the same day at 6 p.m.; extended blue badges can run five business days. | Answerable. The remaining quantities stay open until the supplier delivers them or the buyer cancels them. |
| IF-016 | Passed | Answer | The no-check-in release is 10 minutes after the reservation starts. | Answerable. 10 minutes after the start time of the meeting room reservation |
| IF-017 | Passed | Answer | Reception holds unclaimed items for 21 days. | Answerable. 21 days |
| IF-018 | Passed | Answer | Monday at 3 p.m. is the preceding-business-day cutoff. | Answerable. 3 p.m. on the business day before a guest needs a portable ramp at reception |
| IF-019 | Passed | Answer | The 15-minute sign-in rule and immediate exposure rule are separate. | Unanswerable. There is no waiting period for confirmed exposure of customer records, and there is no specific deadline for public sign-in to declare P1 |
| IF-020 | Passed | Answer | For P2, the first update is due in 60 minutes in the internal support channel. | Answerable. Within 60 minutes of the initial update |
| IF-021 | Passed | Answer | P1 update cadence remains 30 minutes without new information. | Answerable. Every 30 minutes |
| IF-022 | Passed | Answer | Commander authorization, stable recovery and support queue review are all required. | Answerable. P1, P2, and P3 |
| IF-023 | Corrected | Answer | The event name is used for filing; the domestic claim deadline is 14 calendar days. | Answerable. Domestic, under the name 'Group Hotel Booking', and when the incident remains open |
| IF-024 | Passed | Answer | After-hours access is through the south staff entrance; cite the affected site and visitor access constraint. | Answerable. The east entrance is available to staff, and the incident details belong in the incident timeline |
| IF-025 | Passed | Abstain | Travel covers rail, lodging, mileage and transport. No dinner allowance appears. | Answerable. $20 per day for a domestic overnight trip. The maximum occupancy of the largest meeting room is 12 people. |
| IF-026 | Passed | Abstain | Supplier intake names its owner and portal. It gives no activation turnaround. | Unanswerable. Vendor Operations takes 3 business days to activate a newly registered supplier. |
| IF-027 | Passed | Abstain | The visitor badge policy gives return and validity periods and contains no replacement charge. | Answerable. $20.00. The cost of replacing an unreturned orange visitor badge is $20.00. |
| IF-028 | Passed | Abstain | The incident policies define P1 and P2 obligations. They give no P3 reporting deadline. | Answerable. Yes. A P3 incident must be reported to the operations lead within 15 minutes of declaration. |
| IF-029 | Passed | Abstain | The meeting room clause gives a release delay and no room capacities. | Unanswerable. 12. The maximum occupancy of the largest meeting room is 12 people. |
| IF-030 | Passed | Abstain | The international claims clause gives a submission window and no currency conversion rule. | Answerable. 2024-01-01 |
| IF-031 | Passed | Answer | Solo check-ins are required every 60 minutes. | Answerable. Every 30 minutes |
| IF-032 | Passed | Answer | 30 km/h exceeds the material threshold and is below the ladder suspension threshold. | Answerable. Check the weather limits and suspend outdoor ladder work when sustained wind reaches 35 kilometers per hour. At 25 kilometers per hour, unsecured material must be brought indoors even if no ladder work is occurring. |
| IF-033 | Passed | Answer | Monday at 10 a.m. follows the overnight visit return rule. | Answerable. The sampling kits are due on the next business day after the team returns to base, which is 10 a.m. on the first business day after the team returns to base. |
| IF-034 | Passed | Answer | The site code, observation number and capture date are all explicit. | Answerable. The three fields that belong in the filename of a field photograph are Site Code, Observation Number, and Capture Date. |
| IF-035 | Passed | Answer | Routers are loaned for one business day and tablets for three. | Answerable. The tablet has a shorter standard loan, and the two durations are 3 business days and 1 business day respectively. |
| IF-036 | Corrected | Answer | One extension of up to two business days depends on no competing reservation. | Answerable. You should ask the equipment desk for an extension by noon on the last scheduled loan day, and the desk may approve one extension of up to two business days if nobody else has reserved the item. |
| IF-037 | Passed | Answer | The equipment desk must be told before a wet device is plugged in. | Answerable. Check the device with all issued cables and the labeled protective case. For a wet or damaged device, tell the equipment desk before plugging it in. |
| IF-038 | Passed | Answer | The battery cabinet check is recorded each Friday. | Answerable. The equipment desk records the cabinet check each Friday. |
| IF-039 | Passed | Answer | Same-day queue cutoffs are 2:30 p.m. domestic and noon international. | Answerable. Domestic: 2:30 p.m. on business days, International: 12:00 p.m. on business days. |
| IF-040 | Passed | Answer | Take photos before opening and ask the supervisor to witness the broken-seal opening. | Answerable. Before and during opening, the package must be handled with care to prevent damage. |
| IF-041 | Passed | Answer | Authorized returns go to R4. Items awaiting approval go to R2. | Answerable. Bay R4 holds items with return authorization, and Bay R2 holds items without authorization. |
| IF-042 | Passed | Answer | Attach the export and record the logger serial number and report time zone. | Answerable. Attach the logger's export to the dispatch record and record the logger serial number and time zone used by the report. |
| IF-043 | Passed | Answer | Access request lead times are three and seven business days respectively. | Answerable. At least 3 business days before the planned session. |
| IF-044 | Corrected | Answer | Live access has two approvers. Sandbox access has one. | Unanswerable. The partnership lead. |
| IF-045 | Corrected | Answer | The partnership coordinator requests the warehouse lead's escort arrangement; the shift log covers arrival and escort. | Answerable. The warehouse lead and the contractor. |
| IF-046 | Passed | Answer | Record the asset tag for the visit. Report loss within an hour to the equipment desk with the tag and last known location. | Answerable. The visit record, the site code, observation number, and capture date. |
| IF-047 | Passed | Abstain | Loan durations and power precautions supply no minimum checkout charge. | Answerable. 3 business days |
| IF-048 | Passed | Abstain | Warehouse access requires an escort and arrival log. No forklift separation distance appears. | Answerable. 25 kilometers per hour |
| IF-049 | Passed | Abstain | Workspace approval and invitation expiry rules give no failed sign-in threshold. | Answerable. 2 business days |
| IF-050 | Passed | Abstain | Shipment logging and the international queue cutoff do not designate a courier. | Answerable. Standard loan |
