# Wattlas

**Åben styring af solceller og batteri i Home Assistant.**

Wattlas lader batteriet op, når strømmen er billig, og bruger det, når den er dyr. Den passer på dine sikringer imens,
viser hvorfor den gør, som den gør, og kan arbejde sammen med resten af huset: varmepumpe, varmt vand, ladestander og
hvidevarer. Alt kører lokalt hos dig selv, og koden er åben.

![Wattlas live: energiflow mellem sol, elnet, hus og batteri](docs/billeder/live.png)

> ⚠️ **ALPHA.** Wattlas styrer din inverter og dit batteri. Læs [SIKKERHED.md](docs/SIKKERHED.md), før du slår styringen til.
> Du bruger det på eget ansvar.
>
> Wattlas er under aktiv udvikling og opdateres løbende. Se [CHANGELOG.md](CHANGELOG.md) for, hvad der er nyt.

Wattlas lader [EMHASS](https://emhass.readthedocs.io/) lægge en plan for de næste 24–48 timer. Planen bygger på spotpriser,
nettarif, solprognose og husets forbrug. Wattlas følger planen hvert 30. sekund og skriver kun til inverteren, når noget skal ændres.
Hårde grænser for sikringer, batteri og fase-strøm gælder altid, uanset hvad planen siger.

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
| **Dine data** | Typisk hos leverandøren | Bliver i dit hus |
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
| **Sikkerhed** | Startspærre til alt er indstillet, fasegrænse pr. fase, importloft, plan-validering, reserveplan hvis EMHASS forsvinder, automatisk selvforbrug ved fejl, besked ved udfald |
| **Tilsidesættelser** | Lad nu / ingen netladning / gem batteriet / brug batteriet / stop solsalg – altid med udløb |
| **Regler** | Tidsstyrede regler (fx "hverdage 16–21: gem batteriet" eller "nat: lad fra elnettet til 80 %"), med arbejdsdage via Workday, og engangsregler fra en dato og tid til en anden, der udløber af sig selv |
| **Ferie og storm** | Ferie med hjemkomst-dato (standby i ferien, klar når I kommer hjem), "alle er væk", stormvarsel (Meteoalarm/DMI og vindstød), der fylder batteriet |
| **Hvad-hvis** | Beregn planen med andre indstillinger uden at røre den rigtige styring |
| **Fleksible forbrugere** | Lad planen lægge op til tre apparater (fx varmtvandsbeholder eller pool) i de bedste timer via en kontakt i HA |
| **App** | To dashboards: *Wattlas* (live-energiflow, planens logik, økonomi, historik, elpris, solprognose) og *Wattlas Styring* (styring, elbil, regler, overvågning med de seneste beskeder, teknik) |
| **Økonomi** | Sparet i dag/uge/måned/i alt mod et dagligt mål ud fra planen, salget (kr. og kWh, de sidste 30 dage), tilbagebetalingstid, rekorder, ugerapport søndag aften |

## Elbil (eksperimentel)

Vælg din lader under *Konfigurer*, lad Wattlas prøve den af, og styr den fra fanen **Elbil**: lad nu, klar til et klokkeslæt, solladning (med det tilskud fra nettet, du vælger) eller stop.
Har du bilen i Home Assistant, vises dens batteri og rækkevidde, mens den sidder i laderen. Fanen og bilen på forsiden vises kun, når en lader er valgt.
Se [docs/ELBIL.md](docs/ELBIL.md).

| ![Bilen på forsiden](docs/billeder/live_elbil.png) | ![Elbil-fanen](docs/billeder/elbil.png) |
|---|---|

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

| Live | Økonomi | Styring | Planens logik | Elbil |
|---|---|---|---|---|
| ![Live på telefon](docs/billeder/mobil/live.jpg) | ![Økonomi på telefon](docs/billeder/mobil/okonomi.jpg) | ![Styring på telefon](docs/billeder/mobil/styring.jpg) | ![Planens logik på telefon](docs/billeder/mobil/plan.jpg) | ![Elbil på telefon](docs/billeder/mobil/elbil.jpg) |

*Skærmbillederne er fra en rigtig installation (Deye via Solarman, 1.1.1, december – derfor lidt sol), med husets egne tal. Planens logik viser en plan, der sælger fra batteriet i morgenspidsen (indstillingen *Må sælge fra batteriet* er slået til). Billederne fra telefonen og elbilen under opladning er fra 0.5.0 (gammelt logo og faner).*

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
| Growatt MOD/MID TL3-XH (3-faset hybrid, højvolt) lokalt via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus) | **eksperimentel**, ikke kørt i drift; Growatts sky understøttes ikke – se [STYREKANALER.md](docs/STYREKANALER.md) |
| SolaX X3-Hybrid G4 (3-faset, højvolt) lokalt via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus) | **eksperimentel**, ikke kørt i drift – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Sofar HYD 3-faset (Passive Mode) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Solis hybrid 3-faset (Remote Dispatch, plugin Solis FB00) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift; kræver Remote Dispatch i firmwaren – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Growatt SPH (enfaset hybrid, 48 V, fx SPH 3000–6000) lokalt via solax_modbus | **eksperimentel**, ikke kørt i drift; starter i skygge, ingen nedtælling (korte tidsvinduer) – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Growatt SPF off-grid (enfaset, 48 V, fx SPF 5000 ES) via Solar Assistants MQTT | **eksperimentel**, ikke kørt i drift; ingen nedtælling, intet salg – se [STYREKANALER.md](docs/STYREKANALER.md) |
| Sunsynk / Sol-Ark / andre Deye-kloner | brug Deye-kanalen, hvis dine entiteter hedder det samme; ellers skriv din egen ([STYREKANALER.md](docs/STYREKANALER.md)) |

Vi har kun en Deye at teste på. Har du en anden inverter, hjælper vi gerne med at bygge og teste en direkte kobling
sammen med dig – opret et issue og fortæl, hvilken inverter du har.

Begrænsninger i alpha: 48 V-batterier (spændingsvindue 45–58 V; Huawei-, Growatt-, SolaX-, Sofar- og Solis-kanalen omregner deres højvoltbatteri), 3-faset net (undtagen de enfasede SPF- og SPH-kanaler), dansk nettarif med tre tidsperioder
(0–6, 6–17/21–24, 17–21), spotpris fra Energi Data Service eller Nordpool og solprognose i kvarterstal (Helios Forecast anbefales; Solcast virker også).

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
6. [docs/FAQ.md](docs/FAQ.md)

## Udvikling

`custom_components/wattlas/payload/` (kortene) er genereret fra udviklerens
egen installation. Ret ikke direkte i dem i en pull request – beskriv ændringen i en issue. Integrationens egen kode
(`custom_components/wattlas/*.py`) har tests i `tests/`. De kræver `pip install homeassistant` og køres enkeltvis, fx
`python tests/test_installer.py`.

## Licens

MIT – se [LICENSE](LICENSE). Wattlas er ikke tilknyttet Deye, Huawei, Growatt, SolaX, Sofar, Solis, Solar Assistant, Sonnen, SunMate, EMHASS eller Home Assistant.
