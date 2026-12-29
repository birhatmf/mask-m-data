"""olcum/ingilizce.json dosyasını üretir: yapay İngilizce belgeler, uydurma kişiler. Kurallar bu sete bakılarak ayarlanmamalı.

Şablonda {TÜR:değer} kapatılması gereken, {KEEP:değer} kapatılmaması gereken yerdir.
"""
import json
import random
import re
from pathlib import Path

R = random.Random(20261229)
FIRST = "Margaret Steven Emily Brian Laura Jonathan Chloe Rajesh Priya Wei Mei Carlos Sofia Kwame Amara Liam Olivia Dmitri Ingrid Fatima Omar Grace Mark April Hunter Rose Will Joy Victor Hazel".split()
LAST = "Holloway Calloway Bennett Pierce Watson Kumar Patel Zhang Nguyen Ramirez Fernandez Mensah Okafor O'Brien MacDonald Petrov Lindqvist Rahman Haddad Young Baker Stone Price Fields Marsh Whitfield Smith-Jones Ortiz Fischer Cole".split()
TR = ["Ayşe Yılmaz", "Mehmet Demir", "Zeynep Kaya", "Oğuzhan Çelik", "Şule Aydın", "Emre Şahin", "Gülşen Koç", "Burak Öztürk"]
DX = ["type 2 diabetes mellitus", "chronic kidney disease", "Hodgkin lymphoma", "Parkinson disease", "atrial fibrillation", "Crohn disease", "community-acquired pneumonia", "Graves disease", "congestive heart failure", "Bell palsy"]
RX = ["Metformin 500 mg", "Lisinopril 10 mg", "Warfarin 5 mg", "Atorvastatin 40 mg", "Amoxicillin 875 mg", "Levothyroxine 75 mcg", "Prednisone 20 mg", "Gabapentin 300 mg"]
STREET = ["Evergreen Terrace", "Maple Avenue", "Oak Street", "Kingsway Road", "Harbour Lane", "Lincoln Blvd", "St Mary's Close", "Birch Drive"]
CITY = ["Springfield, IL 62704", "Austin, TX 78701", "Leeds LS1 4AP", "Bristol BS1 5TR", "Portland, OR 97205", "Toronto, ON M5V 2T6"]
MONTH = "January February March April May June July August September October November December".split()

DOCS = [
"""DISCHARGE SUMMARY
Patient Name: {PERSON:p1}
Date of Birth: {DOB:dob}    MRN: {ID:mrn}
Attending Physician: {PERSON:p2}, MD

The patient is a 64-year-old with {KEEP:dx1} and {KEEP:dx2} admitted with shortness of breath. {KEEP:rx1} was continued and {KEEP:rx2} was started on day two. The patient's daughter, {PERSON:p3}, was present at discharge and can be reached at {PHONE:ph}.
Follow up with Dr. {PERSON:l4} in two weeks.""",
"""Dear {PERSON:p1},

Thank you for speaking with {PERSON:f2} yesterday. We have updated the delivery address to {ADDR:addr}. If anything looks wrong, reply to this email or call {PHONE:ph}.

Kind regards,
{PERSON:p3}
{KEEP:Customer Support Team}""",
"""THIS AGREEMENT is made on 4 March 2025 between {PERSON:p1}, residing at {ADDR:addr} (the "Tenant"), and {PERSON:p2} (the "Landlord").
1. {KEEP:Rent}. The Tenant shall pay the monthly rent on the first business day of each month.
2. {KEEP:Termination}. Either party may terminate on sixty days' notice.
Tenant SSN: {ID:ssn}    Tenant phone: {PHONE:ph}
Witness: {PERSON:p3}""",
"""Referral letter
Re: {PERSON:p1}, DOB {DOB:dob}, NHS No {ID:nhs}
Thank you for seeing this patient with suspected {KEEP:dx1}. Past history includes {KEEP:dx2}. Current medication: {KEEP:rx1}, {KEEP:rx2}. No known drug allergies.
Yours sincerely,
Dr {PERSON:p2}
{KEEP:General Practitioner}""",
"""hey, can you ask {PERSON:f1} about the {KEEP:staging server}? {PERSON:p2} said the {KEEP:invoice export} fails for one client. their contact is {EMAIL:em}. i'll be back monday - {PERSON:f3}""",
"""Employee\tDate of Birth\tPhone\tEmail\tDepartment
{PERSON:p1}\t{DOB:dob}\t{PHONE:ph}\t{EMAIL:em}\t{KEEP:Finance}
{PERSON:p2}\t{DOB:dob2}\t{PHONE:ph2}\t{EMAIL:em2}\t{KEEP:Human Resources}
{PERSON:p3}\t{DOB:dob3}\t{PHONE:ph3}\t{EMAIL:em3}\t{KEEP:Warehouse}""",
"""Incident report. At around 14:20 {PERSON:p1} slipped near the loading dock. {PERSON:p2} called an ambulance while {PERSON:p3} stayed with the injured worker. {PERSON:l1} was taken to hospital with a suspected {KEEP:wrist fracture}. The {KEEP:safety officer} has reviewed the {KEEP:CCTV footage}.""",
"""CURRICULUM VITAE
{PERSON:P1}
{ADDR:addr} | {PHONE:ph} | {EMAIL:em}
PROFILE
{KEEP:Project manager} with ten years of experience in {KEEP:logistics} and {KEEP:supply chain} planning.
REFERENCES
{PERSON:p2}, former line manager, {EMAIL:em2}""",
"""PROGRESS NOTE
{PERSON:l1} seen on the ward round with {PERSON:p2} (RN). Pain controlled on {KEEP:rx1}. {KEEP:Haemoglobin} stable, {KEEP:creatinine} improving. History of {KEEP:dx1}. Plan discussed with the patient's wife {PERSON:f3}; she agrees. Continue {KEEP:rx2}.""",
"""Insurance claim
Policyholder: {PERSON:p1}
Passport No: {ID:pass}
Date of birth: {DOB:dobl}
Home address: {ADDR:addr}
Claim summary: the insured was treated for {KEEP:dx1} and prescribed {KEEP:rx1}. The treating doctor, {PERSON:p2}, confirmed the dates of admission.""",
"""Meeting minutes
Present: {PERSON:p1}, {PERSON:p2}, {PERSON:t1}, {PERSON:p3}
Apologies: {PERSON:t2}
{PERSON:f1} presented the {KEEP:quarterly budget}. {PERSON:t1} asked whether the {KEEP:marketing plan} could be moved to the autumn. It was agreed that {PERSON:p2} would contact the supplier.""",
"""To whom it may concern,
This letter confirms that {PERSON:t1} (Turkish ID {ID:tckn}) has been employed by our company as a {KEEP:software engineer} since 2019. For questions please contact {PERSON:t2}, {KEEP:HR Manager}, at {EMAIL:em} or {PHONE:trph}.""",
]

# Kurallar yazılırken bakılmayan ikinci set: başka düzenler, başka adlar, başka adresler
AYRI = [
"""OPERATIVE REPORT
Surgeon: {PERSON:p1}
Assistant: {PERSON:p2}, PA-C
Patient: {PERSON:p3}   Account #: {ID:mrn}
Procedure: {KEEP:laparoscopic cholecystectomy}
The patient was brought to the operating room. {KEEP:General anesthesia} was induced by {PERSON:p4}. Estimated blood loss was minimal. Postoperative {KEEP:rx1} was ordered.""",
"""From: {PERSON:p1} <{EMAIL:em}>
To: {PERSON:p2} <{EMAIL:em2}>
Subject: {KEEP:Shipping delay}

Hi {PERSON:f2},
The parcel for {PERSON:p3} was returned. Could you confirm that {ADDR:addr} is correct? His cell is {PHONE:ph}.
Cheers, {PERSON:f1}""",
"""POWER OF ATTORNEY
I, {PERSON:p1}, born on {DOB:dobl}, of {ADDR:addr}, hereby appoint {PERSON:p2} as my attorney to manage {KEEP:my bank accounts} and {KEEP:real property}. Signed in the presence of {PERSON:p3}.""",
"""Full Name,Birth Date,Mobile,Home Address,Position
{PERSON:p1},{DOB:dob},{PHONE:ph},"{ADDR:addr}",{KEEP:Accountant}
{PERSON:p2},{DOB:dob2},{PHONE:ph2},"{ADDR:addr2}",{KEEP:Driver}""",
"""Radiology: {KEEP:CT abdomen and pelvis} with contrast.
Name: {PERSON:P1}  Sex: F  DOB: {DOB:dob}
Findings: The {KEEP:liver} and {KEEP:spleen} are normal. There is a small {KEEP:renal cyst}. No {KEEP:appendicitis}.
Electronically signed by {PERSON:p2}, MD. Results were called to {PERSON:l3} at 16:05.""",
"""Complaint no. 7. The customer, {PERSON:p1}, says that {PERSON:f2} from the {KEEP:billing department} was rude on the phone. She wants a refund to be sent to her husband {PERSON:p3}. Driver's license on file: {ID:pass}.""",
"""Patient reports {KEEP:chest pain} since Tuesday. Mrs {PERSON:l1} lives alone; her son {PERSON:f2} visits daily. {KEEP:dx1} is well controlled on {KEEP:rx1}. Social worker {PERSON:p3} will call on {PHONE:ph}.""",
"""Dear {PERSON:t1},
We are pleased to offer you the position of {KEEP:data analyst} in our Istanbul office. Your line manager will be {PERSON:p1}. Please send a copy of your passport to {EMAIL:em}.
Sincerely,
{PERSON:t2}
{KEEP:Recruitment}""",
]
AYRI_FIRST = "Theodore Beatrice Malik Yuki Hannah Gareth Svetlana Diego Aisha Patrick Naomi Felix Imani Colin Lucia Harpreet Autumn Dean".split()
AYRI_LAST = "Abernathy Delgado Okonkwo Tanaka Fitzgerald Sokolova Vance D'Angelo McAllister Banerjee Lowe Whitaker Kaminski Garcia-Lopez Hughes Rivers Banks".split()
AYRI_STREET = ["Willow Court", "N 5th St", "Pine Ridge Rd", "Victoria Gardens", "Sunset Drive Apt 4B", "High Street"]
AYRI_CITY = ["Denver, CO 80203", "Manchester M1 2WD", "Boise, Idaho 83702", "Brooklyn, NY 11215", "Cardiff CF10 1EP", "Vancouver, BC V6B 1A1"]


def tckn():
    d = [R.randint(1, 9)] + [R.randint(0, 9) for _ in range(8)]
    d.append((7 * sum(d[0:9:2]) - sum(d[1:8:2])) % 10)
    return "".join(map(str, d)) + str(sum(d) % 10)


def values():
    v = {}
    people = [(R.choice(FIRST), R.choice(LAST)) for _ in range(4)]
    for i, (f, l) in enumerate(people, 1):
        v |= {f"p{i}": f"{f} {l}", f"f{i}": f, f"l{i}": l, f"P{i}": f"{f} {l}".upper()}
    v["t1"], v["t2"] = R.sample(TR, 2)
    v["dx1"], v["dx2"] = R.sample(DX, 2)
    v["rx1"], v["rx2"] = R.sample(RX, 2)
    for k in ("dob", "dob2", "dob3"):
        v[k] = R.choice(["{m:02d}/{d:02d}/{y}", "{d:02d}/{m:02d}/{y}", "{y}-{m:02d}-{d:02d}"]).format(m=R.randint(1, 12), d=R.randint(1, 28), y=R.randint(1938, 2004))
    v["dobl"] = f"{R.randint(1, 28)} {R.choice(MONTH)} {R.randint(1938, 2004)}"
    for k in ("ph", "ph2", "ph3"):
        a, b, c = R.randint(201, 989), R.randint(200, 999), R.randint(1000, 9999)
        v[k] = R.choice([f"({a}) {b}-{c}", f"+1 {a}-{b}-{c}", f"{a}.{b}.{c}", f"+44 20 {R.randint(7000, 8999)} {c}", f"07{R.randint(100, 999)} {R.randint(100000, 999999)}"])
    v["trph"] = f"+90 5{R.randint(30, 59)} {R.randint(100, 999)} {R.randint(10, 99)} {R.randint(10, 99)}"
    for k in ("em", "em2", "em3"):
        f, l = R.choice(FIRST), re.sub(r"\W", "", R.choice(LAST))
        v[k] = f"{f}.{l}@{R.choice(['example.com', 'example.org', 'mail.example.net'])}".lower()
    for k in ("addr", "addr2"):
        v[k] = f"{R.randint(2, 980)} {R.choice(STREET)}, {R.choice(CITY)}"
    v["mrn"] = str(R.randint(10**6, 10**8))
    v["ssn"] = f"{R.randint(100, 665)}-{R.randint(10, 99)}-{R.randint(1000, 9999)}"
    v["nhs"] = f"{R.randint(400, 799)} {R.randint(100, 999)} {R.randint(1000, 9999)}"
    v["pass"] = f"{R.choice('CXKLN')}{R.randint(10**7, 10**8 - 1)}"
    v["tckn"] = tckn()
    return v


def build(template):
    v, text, spans, pos = values(), "", [], 0
    for m in re.finditer(r"\{([A-Z]+):([^}]+)\}", template):
        text += template[pos:m.start()]
        word = v.get(m[2], m[2])
        spans.append([len(text), len(text) + len(word), m[1]])
        text += word
        pos = m.end()
    return {"text": text + template[pos:], "spans": spans}


def write(name, docs):
    data = [build(t) for t in docs for _ in range(10)]
    Path(__file__).with_name(name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(name, len(data), "belge", sum(s[2] != "KEEP" for d in data for s in d["spans"]), "kişisel veri", sum(s[2] == "KEEP" for d in data for s in d["spans"]), "korunacak ifade")


if __name__ == "__main__":
    write("ingilizce.json", DOCS)
    FIRST[:], LAST[:], STREET[:], CITY[:] = AYRI_FIRST, AYRI_LAST, AYRI_STREET, AYRI_CITY
    write("ingilizce-ayri.json", AYRI)
