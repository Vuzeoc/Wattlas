# Installation

## Før du starter: kan din maskine trække EMHASS?

Wattlas bruger EMHASS-app'en til at lave planen. EMHASS er et stort program: målt på en Home Assistant Yellow bruger den ca. 430 MB
hukommelse, bare den kører, og mere, mens den regner (hvert 5. minut).

- **Anbefalet:** mindst **4 GB RAM** (fx Raspberry Pi 4 eller 5 med 4 GB, Home Assistant Green eller Yellow, en mini-PC) og gerne en
  **SSD** i stedet for et SD-kort. Se din maskine under *Indstillinger → System → Hardware* og fri plads under *Indstillinger → System → Lagring*.
- **1–2 GB RAM eller et næsten fuldt SD-kort:** EMHASS kan gøre Home Assistant langsom eller få den til at genstarte. Vælg i stedet
  **Wattlas' lette hjerne** i opsætningen – den laver planen selv uden app og kører på alt, hvad Home Assistant kører på (målt: ca. 0,4 kr.
  pr. døgn dyrere end EMHASS). Eller kør EMHASS på en anden maskine i huset (se nedenfor).
- Wattlas' opsætning advarer, hvis maskinen ser for lille ud.

### EMHASS på en anden maskine

EMHASS kan køre i Docker på en PC, en NAS eller en anden Home Assistant – Wattlas bruger den bare over netværket:

1. Installér EMHASS der efter [EMHASS' egen vejledning](https://emhass.readthedocs.io) (Docker), og sæt en API-nøgle.
2. Tjek, at du kan åbne EMHASS' webside fra en anden computer: `http://<maskinens-ip>:5000`.
3. I Wattlas' opsætning (eller *Konfigurer → Forbindelser*): skriv den adresse og nøglen ind i stedet for app'ens.

Maskinen skal være tændt hele tiden. Er EMHASS væk, holder Wattlas op med at styre og sætter inverteren til selvforbrug, til den er tilbage.

## Den nemme vej – uden kommandoer (anbefalet)

> **Se [BILLEDGUIDE.md](BILLEDGUIDE.md)** – hele forløbet med billeder af hver skærm.

1. **Tag en backup af HA** (Indstillinger → System → Sikkerhedskopier).
2. **Markedsplads → Tilføj fra link** → `https://github.com/Vuzeoc/Wattlas` (type: integration) → **Wattlas** → **Installér**,
   og genstart Home Assistant. Første gang beder Markedspladsen dig forbinde en gratis GitHub-konto
   (du får en kode, som indtastes på GitHubs side).
3. **Indstillinger → Enheder og tjenester → Tilføj integration → Wattlas.** Opsætningen fører dig igennem:
   - **Inverter-type** (Deye eller SunMate) og **din inverter** (vælges på en liste). Ekstra inverter uden batteri kan slås til.
   - **Tjek af det, Wattlas skal bruge:** EMHASS-app'en, Energi Data Service, Workday, inverterens entiteter,
     solprognose og vejr. Mangler noget, står der en knap, der åbner den rigtige side. Installér det, og tryk *Send* for
     at tjekke igen.
   - **Forbindelser:** EMHASS-adressen udfyldes selv, når app'en findes. Indsæt API-nøglen fra EMHASS-app'en, og vælg
     solprognose og vejr på listen.
   - **Batteri, elnet og priser:** tallene fra datablade og elregning. Hvert felt har en forklaring.
4. Wattlas lægger automationer, kort og de to dashboards (*Wattlas* og *Wattlas Styring*) på plads og tjekker
   konfigurationen. Går noget galt, rulles alt tilbage.
5. Under **Indstillinger → Reparationer** står *Genstart for at fuldføre Wattlas* → tryk **Genstart**.
6. Efter genstarten overfører Wattlas dine indstillinger. Kun Deye: sæt de 6 tidsprogrammer (se trin 4 nedenfor).
   Fortsæt med [8. Første start](#8-første-start).

Dashboards fra integrationen er i YAML-tilstand og kan ikke redigeres i HA's editor. En ny version installeres fra
Markedspladsen (den ser nye versioner inden for 2 døgn – vil du se dem med det samme: *Markedspladsen → Wattlas → ⋮ → Opdater oplysninger*); Wattlas lægger selv de nye filer på plads og beder om en genstart. Dashboard-filerne
(`/config/wattlas/dashboards/`) overskrives ved en ny version – de gamle gemmes i backup-mappen. Dine indstillinger bevares. Fejler en opdatering, lægges den gamle
version tilbage, og der står en besked under *Reparationer*.

Fjernes integrationen, slår Wattlas først styringen fra (inverteren sættes til selvforbrug) og flytter derefter filerne til
`/config/wattlas_backup_<tidspunkt>/`. Ved hver installation og opdatering beholder Wattlas de 3 nyeste backup-mapper og sletter ældre.

**Uden Markedspladsen:** åbn app'en *Terminal & SSH*, og kør de to linjer nedenfor. Scriptet kopierer kun integrationen
(`custom_components/wattlas`). Genstart derefter HA, og fortsæt fra trin 3 ovenfor. Kør det igen for at opdatere.

```sh
cd /tmp && curl -fsSLO https://raw.githubusercontent.com/Vuzeoc/Wattlas/main/install.sh
sh install.sh
```

> Resten af denne side er den helt manuelle vej uden integrationen (kopiering i hånden) for avancerede brugere.
> Den er også nyttig, hvis du vil forstå, hvad integrationen gør.

## Manuelt: regn med ca. en time

Styringen kan ikke starte, før trin 6 er gjort færdigt. Den har en startspærre.

## 0. Krav

- Home Assistant 2026.11 (testet). Ældre versioner kan mangle `default_entity_id` i template-entiteter.
- En maskine med mindst 4 GB RAM til EMHASS – eller EMHASS på en anden maskine (se *Før du starter* øverst).
- En hybrid-inverter med batteri, som HA kan **både læse og skrive** (se [STYREKANALER.md](STYREKANALER.md)).
- Adgang til `/config` (fx app'en *File editor*, *Studio Code Server* eller *Terminal & SSH*).
- **Tag en backup af HA først** (Indstillinger → System → Sikkerhedskopier).

## 1. Integrationer og apps

| Hvad | Hvorfor | Hvor |
|---|---|---|
| **EMHASS** (app/add-on, version 0.18 eller nyere) | laver planen | Indstillinger → Apps → Butik → tilføj `https://github.com/davidusb-geek/emhass-add-on` |
| **Energi Data Service** (HACS) – *eller Nordpool* | spotpriser → `sensor.energi_data_service` | HACS → søg "Energi Data Service". Sæt pris **inkl. moms**, uden tariffer. Bruger du **Nordpool** (HACS), så vælg dens sensor under *Spotpriser* i opsætningen, og sæt hak, hvis den er uden moms. Øre og MWh klarer Wattlas selv |
| **Workday** (indbygget) | hverdage/fridage i regler → `binary_sensor.workday_sensor` | Indstillinger → Enheder og tjenester → Tilføj → Workday, land Danmark. Hedder entiteten `binary_sensor.workday_sensor_dk` (HA 2026.11), så omdøb den til `binary_sensor.workday_sensor` |
| **SQL** (indbygget) | husprognose og historik fra HA's database – kræver standarddatabasen (SQLite), ikke MariaDB/PostgreSQL | aktiveres automatisk af pakken |
| En **solprognose** med attributten `forecast` (liste af `{datetime, watts}`) | solen i planen | **Helios Forecast** (HACS) anbefales, Wattlas er bygget til den. Andre kræver samme format med kvarterstal, se [SOLPROGNOSE.md](SOLPROGNOSE.md) |
| En **vejr-entitet** (`weather.…`) med timeprognose | temperatur-justeret husforbrug | fx Met.no (indbygget) |
| En **udetemperatur-sensor** (valgfri) | samme | hvilken som helst `sensor.…` i °C. Udelader du den, bruges vejr-entitetens temperatur |
| Inverterens integration | styrekanal | Deye: [ha-solarman](https://github.com/davidrapan/ha-solarman) (HACS). SunMate: SunMate-integrationen |

## 2. EMHASS-app

I EMHASS-app'ens indstillinger:

- Sæt en **API-nøgle** (`emhass_api_token` eller tilsvarende). Gem den. Du skal bruge den i trin 6.
- Lad resten stå. Wattlas sender selv batteri (`set_use_battery`), fleksible forbrugere, priser, prognoser og grænser
  med hvert kald, så app'ens standardindstillinger er fine.

Notér adressen: normalt `http://<din-HA-ip>:5000`. Tjek, at du kan åbne EMHASS' webside på den adresse.

## 3. Kopiér filerne

Har du ikke packages i forvejen, så tilføj det i `configuration.yaml`:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

Kopiér derefter:

- `packages/wattlas/` → `/config/packages/wattlas/` (alle filer)
- **én** styrekanal-mappe, fx `styrekanaler/deye_solarman/` → `/config/packages/wattlas_kanal/`

> Brug aldrig to styrekanaler på én gang. Begge definerer de samme entiteter.

## 4. Styrekanalens navne

Styrekanalen forventer, at inverterens entiteter starter med `min_inverter_` (Deye) eller `min_sunmate_` (SunMate).
Du kan gøre det på én af to måder:

- **A (nemmest):** omdøb enheden i HA (Indstillinger → Enheder → inverteren → ✏️) til `min_inverter`, og sig **ja** til
  at omdøbe entitets-ID'erne.
- **B:** søg og erstat `min_inverter` med dit eget prefix i de to filer
  i `/config/packages/wattlas_kanal/`.

**Kun Deye:** Wattlas bruger Deyes 6 tidsprogrammer med faste skift kl. **01, 05, 09, 13, 17 og 21**. Sæt programtiderne i
inverteren (eller via Solarman) til de tider. Wattlas skriver kun SOC, effekt og netladning pr. program, ikke tiderne.
"Time of use" skal være slået til.

## 5. Genstart og kort

1. Indstillinger → System → Genstart (fuld genstart første gang, fordi SQL og nye helpers kræver det).

2. Kopiér `dist/` → `/config/www/wattlas/` (alle tre filer).
3. Indstillinger → Dashboards → ⋮ → Ressourcer → Tilføj: `/local/wattlas/energi-app-card.js?v=1`, type **JavaScript-modul**.
   (Planens-logik-kortet hentes automatisk fra samme mappe.)
4. Opret to dashboards med URL'erne `wattlas-energi` og `wattlas-styring` (navne: *Wattlas* og *Wattlas Styring*). Indsæt konfigurationen fra
   `dashboards/wattlas.yaml` og `dashboards/wattlas_styring.yaml` (⋮ → Rediger → ⋮ → Rå konfigurationseditor).

## 6. Indstillinger (påkrævet)

Øverst i Wattlas-appen står en gul linje med, hvad der mangler, så længe styringen er spærret
(attributten `mangler` på `binary_sensor.wattlas_konfigureret`). Alle tal er forklaret i
[KONFIGURATION.md](KONFIGURATION.md). Sæt dem under Indstillinger → Enheder og tjenester → Hjælpere (søg "Wattlas"):

- batteri, effekter og strømme (fra inverterens og batteriets datablad)
- sikringer: strøm pr. fase og importloft
- nettarif og afgifter (hentes selv, hvis du vælger netselskab under Konfigurer → Netselskab – ellers fra din netselskabs- og elregning)
- EMHASS-adresse og API-nøgle
- solprognose- og vejr-entitet (udetemperatur-sensor er valgfri)
- batteriets slidpris `wattlas_slid` (står den på 0, regner planen batteriet som gratis at bruge – se KONFIGURATION.md)
- slå *Ugentlig fuldladning* til på **Wattlas Styring → Styring** (integrationen gør det selv; manuelt starter den slukket)

Når `binary_sensor.wattlas_konfigureret` er **on**, er spærren væk.

## 7. Beskeder

Skriv din telefon i *Send også beskeder til* (Wattlas Styring → Overvågning), fx `notify.mobile_app_din_telefon` – eller dit eget
`script.…`, der sender til flere. Beskeden kommer altid også som meddelelse i HA. Test med *Send testbesked* (tjenesten `wattlas.testbesked`).

## 8. Første start

1. Kør *EMHASS – beregn og publicer Helios-plan* (`script.emhass_test_helios`) én gang manuelt. Tjek **Planens logik**:
   er tallene rimelige? Består de 7 tjek?
2. Slå `switch.emhass_styring_aktiv` (**Wattlas styrer**) til **mens du er hjemme og kan se inverteren**.
3. Følg **Overvågning** den første dag. Slå styringen fra, hvis noget ser forkert ud. Wattlas går så tilbage til selvforbrug.

## Afinstallation

**Med integrationen:** Indstillinger → Enheder og tjenester → Wattlas → ⋮ → Slet, og tryk *Genstart* under Reparationer.
Wattlas slår selv styringen fra først.

**Manuelt:** slå styringen fra og vent 1 minut (selvforbrug sættes). Slet derefter mapperne fra trin 3 og 5 og genstart:
`/config/packages/wattlas`, `/config/packages/wattlas_kanal` og `/config/www/wattlas` (stien til packages kan være en
anden hos dig).
Tjek bagefter inverterens tidsprogrammer, og sæt dem som du vil have dem.
