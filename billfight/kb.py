"""Curated knowledge base of public rules (verified source URLs). Letters may only cite these entries, so every legal reference is checkable."""
KB = [
    {"id": "K1", "cite": "No Surprises Act (CMS)", "title": "No Surprises Act: protection from surprise bills",
     "url": "https://www.cms.gov/nosurprises/consumers/understand-your-rights-and-protections",
     "text": "Since January 1, 2022 the No Surprises Act protects people with job-based, marketplace and other private health coverage from surprise bills. "
             "Emergency services are covered even at an out-of-network facility or from an out-of-network provider, without prior authorization. "
             "The patient can be required to pay only the in-network cost-sharing amount, and that amount counts toward the in-network deductible and out-of-pocket maximum. "
             "Out-of-network emergency providers and facilities may not balance bill the patient for the difference."},
    {"id": "K2", "cite": "45 C.F.R. 147.138", "title": "Emergency services coverage and the prudent layperson standard",
     "url": "https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-B/part-147/section-147.138",
     "text": "Non-grandfathered group and individual health plans that cover emergency services must cover them without prior authorization, regardless of whether the provider is in network, "
             "and must apply the same cost-sharing for out-of-network emergency services as for in-network ones. Whether a condition is an emergency is judged by the prudent layperson standard: "
             "a person with an average knowledge of health and medicine who reasonably believes the symptoms could seriously jeopardize health. A final diagnosis does not decide coverage."},
    {"id": "K3", "cite": "29 C.F.R. 2560.503-1", "title": "ERISA claims and appeals procedure for group health plans",
     "url": "https://www.ecfr.gov/current/title-29/subtitle-B/chapter-XXV/subchapter-F/part-2560/section-2560.503-1",
     "text": "A group health plan must give at least 180 days after receiving an adverse benefit determination to file an appeal. The denial notice must state the specific reason and the plan provision relied on, "
             "and describe the appeal process. The claimant is entitled, free of charge, to reasonable access to all documents and records relevant to the claim. "
             "The review must be full and fair, done by someone other than the person who made the first decision, and must consult an appropriate health professional when the denial rests on medical judgment such as medical necessity. "
             "Decisions are due within 72 hours for urgent care claims, 30 days for pre-service claims and 60 days for post-service claims on a single appeal level."},
    {"id": "K4", "cite": "45 C.F.R. 147.136 and HealthCare.gov appeals", "title": "Internal appeals and independent external review",
     "url": "https://www.healthcare.gov/appeal-insurance-company-decision/",
     "text": "Under the Affordable Care Act, if a plan denies a claim the patient can file an internal appeal. If the denial is upheld, the patient can request an external review by an independent reviewer whose decision is binding on the plan. "
             "The request for federal external review generally must be filed within 4 months after receiving the final internal denial. The plan must tell the patient how to request both."},
    {"id": "K5", "cite": "CMS National Correct Coding Initiative (NCCI)", "title": "Unbundling: component codes billed with a comprehensive code",
     "url": "https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits",
     "text": "The National Correct Coding Initiative edits prevent separate payment for services that are components of a more comprehensive code, for example billing individual tests that are already included in a panel. "
             "The edits were developed for Medicare and Medicaid and are widely used by private insurers. Billing component codes separately with the comprehensive code is called unbundling and is a common billing error."},
    {"id": "K6", "cite": "AMA CPT modifiers 76 and 77", "title": "Repeat procedures on the same day require a modifier",
     "url": "https://www.ama-assn.org/practice-management/cpt",
     "text": "When the same procedure is performed more than once on the same day, CPT requires a modifier such as 76 (repeat procedure by the same physician) or 77 (by another physician) and the medical record must support the repeat. "
             "The same code billed twice with the same charge and no modifier is a common sign of an accidental duplicate charge."},
    {"id": "K7", "cite": "45 C.F.R. 164.524 (HIPAA right of access)", "title": "Right to an itemized bill and your records",
     "url": "https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.524",
     "text": "Patients have a right under HIPAA to access and obtain a copy of their health records and billing records held by a provider, generally within 30 days of the request. "
             "An itemized statement lists every charge with its procedure code, date and amount, and is the basis for finding billing errors."},
    {"id": "K8", "cite": "X12 Claim Adjustment Reason Codes", "title": "What claim adjustment reason codes (CARC) mean",
     "url": "https://x12.org/codes/claim-adjustment-reason-codes",
     "text": "Claim Adjustment Reason Codes explain why a payer paid a different amount than billed. Group codes show who is responsible: CO means contractual obligation of the provider, "
             "PR means patient responsibility, OA means other adjustment and PI means payer initiated reduction. An in-network provider generally may not bill the patient for amounts adjusted as CO."},
    {"id": "K9", "cite": "15 U.S.C. 1692g (debt validation)", "title": "Debt collector validation notice",
     "url": "https://www.law.cornell.edu/uscode/text/15/1692g",
     "text": "A debt collector must send a validation notice. If the consumer disputes the debt in writing within 30 days of receiving the notice, the collector must stop collection until it mails verification of the debt."},
    {"id": "K10", "cite": "No Surprises Act: uninsured and self-pay patients (CMS)", "title": "Good Faith Estimate and dispute resolution for uninsured patients",
     "url": "https://www.cms.gov/nosurprises",
     "text": "Providers must give uninsured and self-pay patients a Good Faith Estimate of expected charges. If the final bill is at least $400 more than the estimate, the patient can start the patient-provider dispute resolution process."},
    {"id": "K11", "cite": "State insurance regulators (NAIC)", "title": "Filing a complaint with your state insurance department",
     "url": "https://www.naic.org/state_web_map.htm",
     "text": "Every state has an insurance department that accepts consumer complaints about health insurers, including wrongful denials and delays. Filing a complaint is free and can run in parallel with an appeal."},
    {"id": "K12", "cite": "HealthCare.gov appeals: medical necessity", "title": "Appealing a medical necessity denial",
     "url": "https://www.healthcare.gov/appeal-insurance-company-decision/",
     "text": "To appeal a denial, send the plan a written request that explains why the service should be covered, and attach supporting records such as the treating clinician's notes or a letter of medical necessity. "
             "Ask the plan for the clinical criteria it used. Keep copies of everything and note the dates of calls and letters."},
]
BY_ID = {k["id"]: k for k in KB}

# CARC reasons seen on most denials: code -> (meaning, strategy, kb ids). Meanings follow the X12 code list.
CARC = {
    "1": ("Deductible amount", "Verify the deductible against your plan documents and prior claims this year.", ["K8"]),
    "2": ("Coinsurance amount", "Check coinsurance applies to the allowed amount, not the billed amount.", ["K8"]),
    "3": ("Copayment amount", "Check the copay matches your plan's schedule for this service type.", ["K8"]),
    "4": ("Procedure code inconsistent with modifier or missing modifier", "Ask the provider to resubmit with the correct modifier.", ["K6", "K8"]),
    "11": ("Diagnosis inconsistent with the procedure", "Ask the provider to review diagnosis coding and resubmit a corrected claim.", ["K8"]),
    "16": ("Claim lacks information needed for adjudication", "Usually a clerical gap. Ask the provider to resubmit with the missing information.", ["K8"]),
    "18": ("Exact duplicate claim or service", "Confirm whether this is a true duplicate submission or a repeat service that needs modifier 76 or 77.", ["K6", "K8"]),
    "22": ("Care may be covered by another payer (coordination of benefits)", "Update your other-coverage information with the plan and provider.", ["K8"]),
    "27": ("Expenses incurred after coverage terminated", "Check your coverage dates, and ask the plan to confirm eligibility on the date of service.", ["K8"]),
    "29": ("Time limit for filing has expired", "Ask the provider for proof of timely submission, such as the original claim date.", ["K8"]),
    "45": ("Charge exceeds fee schedule or maximum allowable (contractual adjustment)", "For an in-network provider this amount is written off and not owed by you.", ["K8"]),
    "50": ("Not deemed a medical necessity by the payer", "Appeal with clinician notes and request the clinical criteria used. For emergencies, argue the prudent layperson standard.", ["K3", "K4", "K12"]),
    "55": ("Procedure treated as experimental or investigational", "Request the plan's policy and clinical evidence, and appeal with supporting literature from your clinician.", ["K3", "K4", "K12"]),
    "96": ("Non-covered charge", "Ask which plan provision excludes it and compare with your plan documents. Appeal if the provision does not apply.", ["K3", "K4"]),
    "97": ("Benefit included in the allowance for another service (bundled)", "Check whether the service really is bundled, and whether billing it separately was an error.", ["K5", "K8"]),
    "109": ("Claim not covered by this payer", "Check whether it was sent to the wrong plan. Ask the provider to bill the correct payer.", ["K8"]),
    "119": ("Benefit maximum reached", "Ask the plan for the accumulator showing the maximum and the claims counted toward it.", ["K3"]),
    "197": ("Precertification or authorization absent", "For emergencies no prior authorization may be required. Otherwise ask the provider to request a retro-authorization.", ["K2", "K3", "K4"]),
    "204": ("Service not covered under the patient's current benefit plan", "Ask the plan for the specific provision and compare with your summary of benefits.", ["K3", "K4"]),
    "242": ("Services not provided by network or primary care providers", "If this was an emergency or an out-of-network provider at an in-network facility, the No Surprises Act applies.", ["K1", "K2"]),
    "252": ("An attachment or other documentation is required", "Send the missing documentation and ask for the claim to be reprocessed.", ["K8"]),
}
