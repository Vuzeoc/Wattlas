# Wattlas

**Åben styring af solceller og batteri i Home Assistant.**

Wattlas lader batteriet op, når strømmen er billig, og bruger det, når den er dyr. Den passer på dine sikringer imens,
viser hvorfor den gør, som den gør, og kan arbejde sammen med resten af huset: varmepumpe, varmt vand, ladestander og
hvidevarer. Alt kører lokalt hos dig selv, og koden er åben.

![Wattlas live: energiflow mellem sol, elnet, hus og batteri](docs/billeder/live.png)

**Tryk på en cirkel**, så åbner en boks med tallet lige nu, en graf for døgn, uge, måned eller år og flere tal. Det gælder sol, elnet, hus, batteri, elbil og
inverteren i midten. Se [hvad der står i hver boks](docs/BRUG.md#tryk-på-en-cirkel).

| Batteriet, seneste døgn | Solen, seneste 30 dage |
|---|---|
| ![Boksen Batteri med niveauet det seneste døgn](docs/billeder/boks_batteri.png) | ![Boksen Sol med produktionen pr. dag](docs/billeder/boks_sol.png) |

> ⚠️ **ALPHA.** Wattlas styrer din inverter og dit batteri. Læs [SIKKERHED.md](docs/SIKKERHED.md), før du slår styringen til.
> Du bruger det på eget ansvar.
>
> Wattlas er under aktiv udvikling og opdateres løbende. Se [CHANGELOG.md](CHANGELOG.md) for, hvad der er nyt.

Wattlas lader [EMHASS](https://emhass.readthedocs.io/) lægge en plan for de næste 24–48 timer. Vil du ikke køre EMHASS-app'en, kan Wattlas' egen
lette hjerne lægge planen i stedet (se [INSTALLATION.md](docs/INSTALLATION.md)). Planen bygger på spotpriser,
nettarif, solprognose og husets forbrug. Wattlas følger planen hvert 30. sekund og skriver kun til inverteren, når noget skal ændres.
Hårde grænser for sikringer, batteri og fase-strøm gælder altid, uanset hvad planen siger.

**Der er ingen AI, der styrer.** Planen bliver regnet ud. En AI kan vælges til som hjælp til at finde fejl, men den kan ikke ændre noget – se
[Anlægstjek og AI](#anlægstjek-og-ai).

## Hvorfor Wattlas

Mange anlæg kommer med en færdig AI-styring fra leverandøren. Wattlas blev til, fordi den slags styring faldt ud for tit,
tog beslutninger, man ikke kunne få forklaret, og ikke kunne arbejde sammen med resten af huset.

| | Færdig AI-styring fra leverandøren | Wattlas |
|---|---|---|
| **Hvor den kører** | Typisk i leverandørens sky. Falder forbindelsen ud, står styringen | Lokalt i dit eget Home Assistant |
| **Når noget går galt** | Du opdager det ofte først bagefter | Skifter selv til selvforbrug, sender besked og genoptager |
| **Hvorfor gør den sådan?** | Sjældent en forklaring | Hver beslutning vises med priser og regnestykke, plus 7 automatiske tjek |
| **Sikringerne** | Lader ofte uden at se på, hvad huset bruger imens | Grænse pr. fase og samlet loft, som du selv sætter |
| **Resten af huset** | Kun det udstyr, leverandøren har valgt | Alt, Home Assistant kender, kan kobles på: varmepumper, termostater, ladestander, hvidevarer |
| **Din kontrol** | Få indstillinger | Tilsidesættelser med ét tryk, faste regler og hvad-hvis-beregning |
| **Dine data** | Typisk hos leverandøren | Bliver i dit hus. Vælger du selv en AI på nettet, får den timetal for dine målinger, så tit som du har valgt |
| **Koden** | Lukket | Open source – du kan se og ændre alt |
| **Nye ønsker** | Du venter på leverandøren | Opret et issue – gode forslag bygges ind |

I udviklerens eget hus sparede Wattlas 15–22 kr. om dagen efter slid i en efterårsmåned, sammenlignet med den
almindelige selvforbrugs-styring, inverteren selv kan. Hele historien, tallene bag og hvad der er indbygget i dag, står i
**[docs/OM_WATTLAS.md](docs/OM_WATTLAS.md)**.

Wattlas er open source. Idéer og ønsker er meget velkomne – opret et issue, så bygger vi de gode forslag ind.

## Hvad får du

| | |
|---|---|
| **Styring** | EMHASS-plan (MPC) hvert 5. min., netladning i de billige timer, batteri til de dyre, solsalg kun ved positiv salgspris, ugentlig fuldladning (LiFePO4-balancering) |
| **Salg fra batteriet** | **Eksperimentel og slået fra som standard.** Slået til må planen sælge fra batteriet, når salgsprisen efter tab og slid betaler sig – kun Deye (Solarman eller ESPHome), SunMate, fra 1.1.3 Growatt og Growatt SPH og fra 1.1.5 SolaX, Sofar, Solis og Huawei (ikke prøvet på rigtige invertere; ikke Deye parallel, SPF og Sonnen). Målt på én rigtig Deye via Solarman (om natten, uden sol). ESPHome-vejen er kun prøvet i test og mod en simuleret Deye, og SunMates tal er antaget, ikke målt. Læs [SIKKERHED.md](docs/SIKKERHED.md), før du slår det til |
| **Sælg solen først** | **Eksperimentel og slået fra som standard.** Er salgsprisen højere nu end senere samme dag, sælges solen først, og batteriet fyldes af solen bagefter – kun Growatt (GEN4/VPP), SolaX, Solis og Deye via Solarman. Ikke prøvet på en rigtig inverter (se [BRUG.md](docs/BRUG.md)) |
| **Sikkerhed** | Startspærre til alt er indstillet, fasegrænse pr. fase, importloft, plan-validering, reserveplan hvis EMHASS forsvinder, automatisk selvforbrug ved fejl, besked ved udfald |
| **Tilsidesættelser** | Lad nu / ingen netladning / gem batteriet / brug batteriet / stop solsalg – altid med udløb |
| **Regler** | Tidsstyrede regler (fx "hverdage 16–21: gem batteriet" eller "nat: lad fra elnettet til 80 %"), med arbejdsdage via Workday, og engangsregler fra en dato og tid til en anden, der udløber af sig selv |
| **Ferie og storm** | Ferie med hjemkomst-dato (standby i ferien, klar når I kommer hjem), "alle er væk", stormvarsel (Meteoalarm/DMI og vindstød), der fylder batteriet |
| **Hvad-hvis** | Beregn planen med andre indstillinger uden at røre den rigtige styring |
| **Fleksible forbrugere** | Lad planen lægge op til tre apparater (fx varmtvandsbeholder eller pool) i de bedste timer via en kontakt i HA |
| **App** | To dashboards: *Wattlas* (live-energiflow, planens logik, økonomi, historik, elpris, solprognose) og *Wattlas Styring* (styring, elbil, regler, overvågning med de seneste beskeder, Anlægstjek, teknik) |
| **Anlægstjek** | Sammenligner strenge, batterier, faser, varmepumpe og forbrug med det, der er normalt hos dig, og gemmer det, den finder, i en historik |
| **Økonomi** | Sparet i dag/uge/måned/i alt mod et dagligt mål ud fra planen, salget (kr. og kWh, de sidste 30 dage), tilbagebetalingstid, rekorder, ugerapport søndag aften |

## Elbil (eksperimentel)

Vælg din lader under *Konfigurer*, lad Wattlas prøve den af, og styr den fra fanen **Elbil**: lad nu, *Auto*, solladning (med det tilskud fra nettet, du vælger) eller stop.
I *Auto* lader bilen i de billigste timer. Du vælger selv, om den skal være klar til et klokkeslæt, om lørdag og søndag skal have deres egen tid, eller om den bare skal lade, når det er billigst.
Wattlas lærer, hvor meget din bil tager, så ladetiden passer. Har du en plug-in-hybrid, lader *Auto* kun, når strømmen er billigere end benzin. Benzinprisen hentes automatisk (listeprisen hos OK).
Har du bilen i Home Assistant, vises dens batteri og rækkevidde, mens den sidder i laderen. Fanen og bilen på forsiden vises kun, når en lader er valgt.

Wattlas skruer op og ned for laderens strøm i ampere, hvis laderen kan det, ellers starter og stopper den. Laderen findes selv, når den er sat op med en af
disse integrationer: OCPP, Easee, Zaptec, go-e, Wallbox, Garo, Charge Amps, ABB, NexBlue, Ohme, OpenEVSE, Peblar, Alfen, V2C, Webasto og Mennekes. Andre
ladere kan peges på i hånden. Kun en OCPP-lader er prøvet med en rigtig bil; de andre er prøvet i de automatiske tests. Med en Easee kan Wattlas skifte til én fase,
når solen ikke rækker til tre (eksperimentel, slået fra fra start). Andre ladere skifter ikke mellem 1 og 3 faser.
Se [docs/ELBIL.md](docs/ELBIL.md).

| ![Bilen på forsiden](docs/billeder/live_elbil.png) | ![Elbil-fanen](docs/billeder/elbil.png) |
|---|---|

## Anlægstjek og AI

Jeg har lavet Anlægstjek, fordi jeg selv har oplevet fejl på mit anlæg, som ikke giver en fejlmelding.

Hvis det ene af to batterier falder ud, kan det andet stadig blive ladet op til 100 %. Det ser ud til, at alt fungerer, selv om halvdelen af
batterikapaciteten er væk. Det samme gælder, hvis en solcellestreng pludselig giver mindre end normalt, eller bilen kun lader med 3 kW, selv om den plejer at
lade med 11 kW.

Den slags vil jeg gerne have Wattlas til at opdage, så man slipper for selv at gennemgå sine målinger hver dag.

![Anlægstjek i Wattlas Styring](docs/billeder/anlaegstjek.png)

*Billederne i dette afsnit er fra et simuleret hus. Det ene batteri er sat ud af drift 10/12.*

**Wattlas regner selv.** Den finder målingerne på din inverter i Home Assistant og sammenligner dem med det, der er normalt hos dig: strenge, batterier, faser,
inverter, varmepumpe, husets forbrug og elbil-laderen – det, du har. Det er almindelige regnestykker, og de kræver ingen AI.
- Det, der kan ses direkte, meldes med det samme, fx en streng uden spænding, mens de andre har sol
- Det gradvise kræver flere dage eller uger at sammenligne med
- Siden viser også det, der *ikke* kan overvåges hos dig, og hvorfor

**Alt gemmes i en historik**: hvad der skete, hvornår det begyndte, hvad der er målt, og om det er normalt igen. Aktive hændelser bliver stående, til de er løst.
Overståede gemmes i mindst 12 måneder.

| ![Historik over hændelser](docs/billeder/haendelser.png) | ![Batterihistorik i 3D](docs/billeder/batteri_3d.png) |
|---|---|

### Skal jeg bruge AI?
Nej. Det er frivilligt og slået fra, til du selv vælger en. Wattlas virker også uden.

Vælger du en, læser den de samme målinger og peger på ting, Wattlas ikke har en regel for. Wattlas regner hvert fund efter, før det bliver vist. Holder det ikke,
bliver det smidt væk.

![Spørg AI på Anlægstjek](docs/billeder/ai_analyse.png)

*Det samme simulerede hus, men med begge batterier i drift og 1.600 W ekstra forbrug midt på dagen fra 8/12. Svaret er fra Google Gemini.*

### Hvad styrer AI'en?
Ingenting. Den kan hverken ændre indstillinger, starte eller stoppe opladning eller ændre den plan, Wattlas har beregnet.

Wattlas finder den billigste løsning ved at regne på elpriser, nettarif, solprognose og husets forbrug. Jeg ønsker ikke, at en AI skal gætte sig til, hvornår mit
batteri skal lades op, eller hvornår jeg skal sælge strøm.

### Hvad bliver sendt, og hvor tit?
- Du vælger selv AI'en blandt dem, der er sat op i Home Assistant, fx Google Gemini eller en model på din egen computer
- Du vælger selv, hvor tit: kun når du trykker, ugentligt, dagligt eller to gange dagligt. Siden viser antallet af kald
- Den får tal for målingerne og Wattlas' egne navne for dem (*Streng 1, spænding*). Ingen adresse, entitetsnavne eller noter. Du kan se teksten på siden
- Bruger du en tjeneste på nettet som Google Gemini, bliver tallene behandlet dér

### Hvor lang tid går der, før det virker?
Wattlas skal have noget at sammenligne med. Regn med 14 dage, før den kan sige, hvad der er normalt hos dig. Har Home Assistant allerede målt i længere tid,
bruger den de sidste 60 dage. Et langsomt fald kræver mindst 30 dage. Det, der kan ses direkte, kan den melde, så snart den har set anlægget virke normalt.

### Det kan den ikke
- Den kan tage fejl begge veje. At der ikke står noget, betyder ikke, at alt er i orden
- Den siger, hvad der er målt, og hvad det kan skyldes. Den kan ikke se, om en del er defekt
- Én solcellestreng eller ét batteri alene har ikke et andet at blive sammenlignet med. Vender strengene forskelligt, er sammenligningen usikker, og så kan det ende
  som en observation uden besked
- Et pludseligt fald på under ca. 20 % på en streng bliver normalt ikke fundet. Et langsomt fald ses først ved ca. 10 %, og kun på strenge, der vender ens
- Målinger, som Home Assistant ikke gemmer timetal for, kan ikke overvåges

Reglerne er prøvet på to måneders målinger fra mit eget anlæg (to Deye-invertere) med indlagte fejl og på simulerede anlæg. De er ikke prøvet hos andre endnu.

Mere i [BRUG.md](docs/BRUG.md#wattlas-styring--anlægstjek). Sådan sætter du Google Gemini op: [GEMINI.md](docs/GEMINI.md).

## Sådan ser det ud

### Wattlas – appen

**Planens logik** (lige efter Live): hvad EMHASS har planlagt, hvorfor, og 7 automatiske tjek.

![Planens logik](docs/billeder/plan.png)

| Økonomi: sparet mod dagens mål fra planen, tilbagebetalingstid og salget | Historik: produktion, forbrug, salg og batteri |
|---|---|
| ![Økonomi](docs/billeder/okonomi.png) | ![Historik](docs/billeder/historik.png) |

| Elpris time for time, inkl. tariffer | Solprognose mod målt produktion |
|---|---|
| ![Elpris](docs/billeder/elpris.png) | ![Solprognose](docs/billeder/sol.png) |

### Wattlas Styring

**Styring:** status, elpris og manuel tilsidesættelse. Vælg varighed (30 min, 1, 2 eller 4 timer eller til midnat) og
ladeniveau (60, 80 eller 100 %), og tryk *Lad nu*, *Ingen netopladning*, *Gem batteriet*, *Brug batteriet* eller *Stop solsalg* – med *Må sælge fra batteriet* slået til også *Sælg batteriet*
(ned til 50 %, 30 % eller reserven, eksperimentel; findes også som regel).
Tilsidesættelsen udløber altid af sig selv. Øverst står, hvad styringen gør lige nu (fx *Batteriet hviler* eller *Sælger fra batteriet*).

![Styring med manuel tilsidesættelse](docs/billeder/styring.png)

**Avancerede indstillinger:** reserve, slut-niveau, net-loft, batterislid, ugentlig fuldladning, *må sælge fra batteriet*
(eksperimentel, slået fra som standard) og *hvad-hvis*-beregning.

![Indstillinger til optimeringen og hvad-hvis](docs/billeder/styring_avanceret.png)

| Regler: faste tidsrum og engangsregler med dato og tid | Overvågning: advarsler, forbindelser og de seneste beskeder |
|---|---|
| ![Regler](docs/billeder/regler.png) | ![Overvågning](docs/billeder/overvaagning.png) |

| Teknik: strenge (PV), spænding, strøm og effekt pr. fase | Teknik: batteri, inverterens indstillinger og tidsprogrammer |
|---|---|
| ![Teknik – inverter og net](docs/billeder/teknik.png) | ![Teknik – batteri og tidsprogrammer](docs/billeder/teknik_batteri.png) |

### På telefonen

| Live | Tryk på batteriet | Økonomi | Styring | Planens logik | Elbil |
|---|---|---|---|---|---|
| ![Live på telefon](docs/billeder/mobil/live.jpg) | ![Boksen Batteri på telefon](docs/billeder/mobil/boks.jpg) | ![Økonomi på telefon](docs/billeder/mobil/okonomi.jpg) | ![Styring på telefon](docs/billeder/mobil/styring.jpg) | ![Planens logik på telefon](docs/billeder/mobil/plan.jpg) | ![Elbil på telefon](docs/billeder/mobil/elbil.jpg) |

*Billederne af Live, boksene og Anlægstjek er fra et simuleret hus. De andre er fra en rigtig installation (Deye via Solarman, 1.1.1, december – derfor lidt sol), med husets egne tal. Planens logik viser en plan, der sælger fra batteriet i morgenspidsen (indstillingen *Må sælge fra batteriet* er slået til). De andre billeder fra telefonen er fra 0.5.0 (gammelt logo og faner). Siden Anlægstjek kom til i 1.1.11 og er ikke med i menuen på de ældre billeder.*

## Hvilke invertere

Wattlas taler med inverteren gennem en **styrekanal** – den del af integrationen, der oversætter planen til netop din inverter. Kernen er den samme for alle.

| Styrekanal | Status |
|---|---|
| Deye (3-faset, lavvolt-batteri) via [ha-solarman](https://github.com/davidrapan/ha-solarman) | kører i drift hos udvikleren (styring, nødstop og opdateringer prøvet på den rigtige inverter) |
| to Deye i parallel (master + slave, fælles batteri) via ha-solarman | **eksperimentel**, ikke kørt på et rigtigt parallelanlæg – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Deye (3-faset, lavvolt) via ESPHome ([klatremis/esphome-for-deye](https://github.com/klatremis/esphome-for-deye), ESP32 + RS485) | **eksperimentel**, ikke kørt på en rigtig inverter – se [STYREKANALER.md](docs/STYREKANALER.md) |
| SunMate.IO pulse styrer inverteren | **ikke testet** med denne version |
| Huawei SUN2000 + LUNA2000 med Huawei-elmåler eller EMMA via [Huawei Solar](https://github.com/wlcrs/huawei_solar) | testet mod en simuleret Huawei, **ikke kørt i drift endnu**; EMMA-udgaven er eksperimentel – se [STYREKANALER.md](docs/STYREKANALER.md) |
| SonnenBatterie via det lokale API v2 (fw 1.40+), bidrag fra [hornbech](https://github.com/hornbech) | **eksperimentel**, ikke kørt i drift; kan ikke stoppe solsalg eller gemme batteriet – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Growatt MOD/MID TL3-XH og 3-faset SPH med VPP (fx SPH 10000TL3 BH-UP), højvolt, lokalt via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus) | **eksperimentel**, ikke kørt i drift; kun via solax_modbus (ikke Growatts sky eller andre Growatt-integrationer). MOD TL3-HU er ikke prøvet – se [STYREKANALER.md](docs/STYREKANALER.md) |
| SolaX X3-Hybrid G4 (3-faset, højvolt) lokalt via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus) | **eksperimentel**, ikke kørt i drift – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Sofar HYD 3-faset (Passive Mode) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Solis hybrid 3-faset (Remote Dispatch, plugin Solis FB00) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift; kræver Remote Dispatch i firmwaren – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Growatt SPH (enfaset hybrid, 48 V, fx SPH 3000–6000) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift; starter i skygge, ingen nedtælling (korte tidsvinduer) – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Growatt SPF off-grid (enfaset, 48 V, fx SPF 5000 ES) via Solar Assistants MQTT | **eksperimentel**, ikke kørt i drift; ingen nedtælling, intet salg – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Sunsynk / Sol-Ark / andre Deye-kloner | brug Deye-kanalen, hvis dine entiteter hedder det samme; ellers skriv din egen ([STYREKANALER.md](docs/STYREKANALER.md)) |

Vi har kun en Deye at teste på. Har du en anden inverter, hjælper vi gerne med at bygge og teste en direkte kobling
sammen med dig – opret et issue og fortæl, hvilken inverter du har.

Begrænsninger i alpha:
- **Batteri:** Huawei-, Growatt- (ikke enfaset SPH og SPF), SolaX-, Sofar- og Solis-kanalen er til højvoltbatterier. De regner selv om, og batteriets eget BMS
  passer på spændingen. De andre kanaler er til 48 V-batterier, og dér er 45–58 V en fast sikkerhedsgrænse. Wattlas planlægger ud fra SOC og de grænser for strøm og effekt, du skriver i opsætningen
- 3-faset net (undtagen de enfasede SPF- og SPH-kanaler)
- Dansk nettarif med tre tidsperioder (0–6, 6–17/21–24, 17–21) og spotpris fra Energi Data Service eller Nordpool
- Solprognose i kvarterstal (Helios Forecast anbefales; Solcast virker også). Har du kun batteri, vælger du *Jeg har ingen solceller* i opsætningen
- Home Assistant 2026.11 eller nyere

## Kom i gang

1. **[docs/BILLEDGUIDE.md](docs/BILLEDGUIDE.md) – installationen trin for trin med billeder.**
   Uddybning og manuel installation: [docs/INSTALLATION.md](docs/INSTALLATION.md) – installér *Wattlas* fra Markedspladsen, og tilføj integrationen.
   Opsætningen tjekker, om du mangler noget, viser vej til det og spørger om dine tal. Wattlas lægger intet i `/config` (ingen YAML).
   Ingen kommandoer. (Uden Markedspladsen kan `install.sh` lægge integrationen ind; helt manuel installation findes også.)
2. [docs/KONFIGURATION.md](docs/KONFIGURATION.md) – hvad hvert tal betyder, og hvordan du finder dit.
3. [docs/BRUG.md](docs/BRUG.md) – sådan bruger du styringen: tilsidesættelser, indstillinger, hvad-hvis, fleksibel
   forbruger, regler og planens logik.
4. [docs/OM_WATTLAS.md](docs/OM_WATTLAS.md) – hvorfor Wattlas findes, sammenligning med en færdig AI-styring og et eksempel fra et rigtigt hus.
5. [docs/SOLPROGNOSE.md](docs/SOLPROGNOSE.md) – hvorfor Helios Forecast, og hvad en anden prognose skal kunne.
6. [docs/GEMINI.md](docs/GEMINI.md) – valgfrit: sæt Google Gemini op som AI til Anlægstjek.
7. [docs/FAQ.md](docs/FAQ.md)

## Udvikling

`custom_components/wattlas/payload/` (kortene) er genereret fra udviklerens
egen installation. Ret ikke direkte i dem i en pull request – beskriv ændringen i en issue. Integrationens egen kode
(`custom_components/wattlas/*.py`) har tests i `tests/`. De kræver `pip install homeassistant` og køres enkeltvis, fx
`python tests/test_installer.py`.

## Licens

MIT – se [LICENSE](LICENSE). Wattlas er ikke tilknyttet Deye, Huawei, Growatt, SolaX, Sofar, Solis, Solar Assistant, Sonnen, SunMate, EMHASS eller Home Assistant.
