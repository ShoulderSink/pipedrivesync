# System Oversigt: Daglig Pipedrive Revenue Sync

**Til:** Ikke-tekniske brugere · Salgsteam · ShoulderSink ledelse  
**Sidst opdateret:** 2026-05-15

---

## Hvad gør systemet?

Hver morgen kl. 07:00 henter systemet automatisk årets omsætning (ekskl. moms) for alle ShoulderSinks DK-resellere fra e-conomic og opdaterer deres deals i Pipedrive — helt uden at nogen behøver gøre noget manuelt.

**Eksempel:** BOTT har i år købt for 67.320 kr. Systemet ser det, og flytter automatisk BOTT's deal fra kolonnen `<50` til `<150` i Pipedrive.

---

## Omsætningsniveauer

| Omsætning (år til dato) | Stage i Pipedrive |
|---|---|
| 0 kr — ingen handler | Ingen omsætning |
| 1 – 19.999 kr | \<20 |
| 20.000 – 49.999 kr | \<50 |
| 50.000 – 149.999 kr | \<150 |
| 150.000 kr og derover | 150+ |

---

## Hvornår kører det?

Automatisk **hver dag kl. 07:00** (dansk vintertid). I sommertid kl. 08:00.

Det kan også startes manuelt med ét klik i GitHub (se nedenfor).

---

## Hvad kræves af dig?

### Første gang (opsætning)

Du skal lægge tre hemmelige nøgler ind i GitHub — ligesom et kodeord der kun systemet kender:

| Hvad | Hvor finder du den |
|---|---|
| **E_CONOMIC_APP_SECRET** | e-conomic → Indstillinger → Udvidelser → Apps → "App secret token" |
| **E_CONOMIC_AGREEMENT_TOKEN** | e-conomic → Indstillinger → Udvidelser → Apps → "Agreement grant token" |
| **PIPEDRIVE_TOKEN** | Pipedrive → Personlige indstillinger → API → "Din personlige API-nøgle" |

Disse lægges ind under: **GitHub → Settings → Secrets and variables → Actions → New repository secret**

### Godkendelse af live-kørsel

Systemet starter i **preview-tilstand** (READ_ONLY=true): det viser præcis hvad der *ville* blive ændret, men rører ikke Pipedrive. Når du har tjekket loggen og er tilfreds:

1. Gå til **GitHub → Settings → Secrets and variables → Actions → Variables**
2. Skift `READ_ONLY` fra `true` til `false`
3. Fra næste kørsel opdateres Pipedrive automatisk

---

## Hvad logges der?

Hver kørsel producerer en log der viser hvad der skete. Du kan se den under **GitHub → Actions → seneste kørsel**.

Eksempel på en log:

```
[VILLE]   BOTT                                  Ingen omsætning → <150        67.320 kr
[VILLE]   Sortimo                               uændret (<50)                  34.100 kr
[NOMATCH] Finnerup                              ingen match i e-conomic
[SKIP]    Semler Fleet                          ingen omsætning, allerede korrekt
```

**[VILLE]** — deal ville blive flyttet (preview-tilstand)  
**[MOVED]** — deal er blevet flyttet (live-tilstand)  
**[INFO]** — ingen ændring nødvendig  
**[NOMATCH]** — firmaet kunne ikke matches mod e-conomic (kræver evt. manuel tilpasning)  

---

## Sikkerhed

- Alle API-nøgler er krypteret i GitHub og er **aldrig** synlige i koden eller logfiler
- Systemet kan kun *læse* fra e-conomic — det ændrer aldrig fakturaer eller kunddata
- Pipedrive-opdateringer sker kun hvis READ_ONLY er sat til `false`

---

## Hvad hvis noget går galt?

Hvis en kørsel fejler, markerer GitHub den med et rødt kryds og kan sende en e-mail notifikation.

**Typiske årsager og løsning:**

| Problem | Løsning |
|---|---|
| "Manglende environment variables" | En API-nøgle mangler i GitHub Secrets — tjek opsætningen |
| "Pipeline 'DK resellers' ikke fundet" | Tjek at pipeline-navnet i Pipedrive staves præcis rigtigt |
| "[NOMATCH]" for et firma | Firmanavnet i Pipedrive matcher ikke e-conomic — kontakt udvikler for at tilføje manuelt |
| Kørsel fejler uden klar besked | Se den fulde log i GitHub Actions → klik på den røde kørsel |

---

## Teknisk overblik (for udviklere)

```
pipedrive_sync.py          — Hoved-script (Python 3.11, kun 'requests' dependency)
.github/workflows/sync.yml — GitHub Actions workflow (daglig cron: 0 6 * * *)
.env.example               — Skabelon for lokale credentials
```

**Flow:**
1. Henter YTD-omsætning fra `https://restapi.e-conomic.com/invoices/booked` per reseller
2. Finder Pipedrive pipeline "DK resellers" og alle åbne deals
3. Matcher org-navne mod e-conomic med fuzzy matching (difflib, threshold 0.55)
4. Sammenligner nuværende stage med beregnet stage
5. PATCH `/deals/{id}` i Pipedrive for deals der skal flyttes (kun hvis READ_ONLY=false)

Kendte kundernumre er hardkodet i `CUST_MAP` (30 resellere fra `fill_reseller_desktop.py`).
