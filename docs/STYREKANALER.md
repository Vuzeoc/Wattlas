# Styrekanaler

Kernen kender ikke din inverter. Den læser og skriver kun **Wattlas-entiteter**. En styrekanal oversætter dem til inverterens
rigtige entiteter. Den er en del af integrationen og vælges i opsætningen (trinnet *Din inverter*) – præcis én.

**Eksperimentel kanal eller nyt anlæg?** Kør først med **Skygge (vis kun)** slået til (Wattlas Styring → Styring): Wattlas
viser så, hvad den ville skrive til inverteren, uden at skrive det. Ser det rigtigt ud et døgn, så slå skyggen fra.

## Kontrakten

En styrekanal skal definere:

**Styring (skrives af Wattlas)**

| Entitet | Type | Betydning |
|---|---|---|
| `switch.wattlas_netladning` | switch | netladning generelt til/fra |
| `switch.emhass_netladning_p1` … `p6` | switch | netladning i tidsprogram 1–6 |
| `number.wattlas_netladestroem` | number (A) | netladestrøm; `min`/`max`/`step` som inverteren |
| `number.wattlas_program_1_soc` … `6_soc` | number (%) | mål-SOC pr. tidsprogram |
| `number.wattlas_program_1_power` … `6_power` | number (W) | maks. effekt pr. tidsprogram |
| `switch.wattlas_solsalg` | switch | salg af overskudssol til/fra |

Tidsprogrammerne skifter kl. 01, 05, 09, 13, 17 og 21 (program 1 = 01–05 … program 6 = 21–01).

**Aflæsning**

| Entitet | Betydning |
|---|---|
| `sensor.wattlas_maks_ladestroem` / `_afladestroem` | inverterens indstillede batterigrænser (A) |
| `binary_sensor.wattlas_tidsprogram_aktiv` | inverterens tidsprogrammer er slået til |
| `binary_sensor.wattlas_forbindelse` | inverteren svarer |
| `binary_sensor.wattlas_pv_maaling_ok` | PV-effekten kan læses |
| `binary_sensor.emhass_styrekanal_ok` | alt ovenstående er klar (Wattlas overtager kun, når den er on) |
| `sensor.emhass_solproduktion_samlet` | samlet PV-effekt (W) |
| `sensor.wattlas_i_dag_produktion` / `_koebt` / `_solgt` / `_forbrug` / `_ladet` / `_afladet` | dagstællere (kWh, `total_increasing`) |
| `sensor.wattlas_total_produktion` / `_koebt` / `_solgt` / `_forbrug` | totaler (kWh) |

Brug totalerne (`sensor.wattlas_total_*`) i HA's energipanel. Hos Deye med GEN-port er `sensor.wattlas_i_dag_produktion` summen af to
dagstællere, der ikke nulstilles samtidig ved midnat, så dens egen statistik tæller lidt dobbelt hver nat (kortets *Historik* bruger
totalen). Skifter du styrekanal eller inverter, kan totalerne springe (en anden tæller): Wattlas' *Historik* klipper timer over
1000 kWh væk, men HA's energipanel viser springet.

**Målinger** (integrationens egne sensorer – ingen YAML): `sensor.emhass_m_*` for last, net, batteri (W, SOC, V, °C), inverter-status og
temperatur, eksterne CT pr. fase (W) og netspænding pr. fase (V), plus `sensor.emhass_maalekilde` (`Deye`, `Solarman`,
`SunMate`, `Huawei`, `Growatt`, `ESPHome`, `Sonnen`, `SolaX`, `Sofar`, `Solis` eller `SPF`). Hvert sæt kontrolleres for alder (højst 90 s), før det bruges.
`binary_sensor.emhass_styrekanal_ok` er også integrationens; begge læser kanalens entiteter med dit prefix.

**Nettets total (1.1.4).** Hvor fasetallene er rigtige målinger ved netforbindelsen, er nettet i Wattlas summen af de tre faser, og
husforbruget rettes med samme forskel (huset = kanalens husforbrug + summen − kanalens net). Kanalens eget tal står i egenskaben `net_kanal`
på `sensor.emhass_maalekilde`. Grund (målt på en Deye via Solarman): i *Export First* melder *Grid Power* inverterens **interne** strømtang i stedet for de
eksterne ved netforbindelsen – salget så ca. 1,4 kW for stort ud og huset ca. 1,4 kW for lille (Deyes *Load Power*; også dens forbrugstæller
står stille under salget). Deyes tællere for køb og salg følger de eksterne og er ikke ramt.

| Kanal | Faserne er | Nettet i Wattlas |
|---|---|---|
| Deye via Solarman, Deye parallel (masterens CT'er), Deye via ESPHome, SunMate, Deyes hjemmemåler | de eksterne strømtænger ved netforbindelsen | summen af faserne |
| Huawei, Huawei med EMMA | elmålerens udveksling pr. fase | summen af faserne |
| Sofar, SolaX, Solis | elmålerens udveksling pr. fase | summen af faserne |
| Growatt (GEN4) | ét skøn, `(2 × hus + net) / 3`, på alle tre (en trefaset elbil ligeligt på tre) | kanalens total |
| Growatt SPH | den værste fase, der kan opstå, på alle tre | kanalens total |
| Growatt SPF | kun L1 (= nettet), L2 og L3 er 0 | kanalens total |
| Sonnen | husets forbrug pr. fase, ikke nettet | kanalens total |
| Elmåleren som netmåling (AMS-læser) | strøm pr. fase uden fortegn (kun til faseværnet) | elmålerens køb − salg (sammenlignes med summen) |

Kanalens total bruges i stedet, når en fase ikke er et tal (ukendt, utilgængelig, nan, tekst), når alle tre er 0 (ingen eksterne
strømtænger), eller når kanalen melder køb, og faserne viser mere end 300 W + 10 % mindre (en strømtang mangler eller sidder forkert) – så
kan importloftet aldrig få mere plads, end den tolerance giver. Melder kanalen salg, gælder faserne, også når de viser mere salg (fx en
AC-koblet inverter 2 på nettets side, der sælger med). Ved salg viser summen den eksport, der faktisk går ud ved netforbindelsen; den
bruges til eksportloftet og salgets bekræftelse – ligesom fasegrænsen allerede bruger de samme tre faser. Sidder en ekstern strømtang ikke
ved netforbindelsen, er både fasegrænsen og nettet forkert: de tre eksterne strømtænger er et krav for Deye-kanalerne.

## Deye via Solarman

Til Deye SUN-xxK-SG0xLP3 (3-faset, 48 V-batteri) med [ha-solarman](https://github.com/davidrapan/ha-solarman). Prefix:
`min_inverter`. Netladning pr. program skrives som valget `Grid`/`Disabled` i `select.min_inverter_program_N_charging`.
Solarman genlæser først en skrivning efter et par minutter. Det er normalt.

Valgfrit: har du også en *Deye Home Monitor*-integration (`sensor.deye_home_monitor_*`), bruges den som hurtigste målekilde
med Solarman som reserve. Uden den bruges Solarman.

**Sunsynk / Sol-Ark og andre Deye-kloner** bruger typisk samme Modbus-registre. Hedder dine Solarman-entiteter det samme
(efter prefix), virker Deye-kanalen direkte. Ellers kopiér den og ret navnene.

**Ingen nedtælling.** Netladningen ligger i Deyes egne tidsprogrammer. Går Home Assistant ned under netladning, bliver
programmet stående: inverteren lader fra nettet i programmets tidsrum, også de næste nætter, til målet er nået – uden Wattlas'
fasegrænse. Sæt inverterens egen grænse for køb fra nettet, hvis din model har en, og slå netladningen fra i Deyes app, hvis HA er
nede længe. Det samme gælder de to andre Deye-kanaler og SunMate.

**Sælg solen først** (1.1.17, eksperimentel, standard fra, kun denne kanal). Deye har ingen "hold batteriet", så Wattlas sænker
`number.min_inverter_battery_max_charging_current` til 10 A (ca. 500 W), mens solen sælges. Dit eget tal huskes, før der skrives, og sættes tilbage,
når solen ikke sælges mere, når styringen slås fra, og ved nedlukning og genstart. Ændrer du selv tallet i Home Assistant imens, gælder dit. Ændrer du det i
Deyes app lige før eller under et kort hold, kan det gamle blive skrevet tilbage: Solarman læser først indstillingerne efter op til 5 min. Højst ét hold pr. halve time
og seks i døgnet. Kræver, at *solsalg* er slået til, mindst 1200 W soloverskud og et 48 V-batteri. Grænsen på seks tæller forfra, hvis Home Assistant genstarter, eller du slår indstillingen fra
og til. Imens sættes programmets effekt til hele afladegrænsen i stedet for 0 W, så inverteren ikke lukker for solen. At resten af solen så sendes ud,
og at 0 W ellers kunne lukke for den, er antaget, ikke målt.

**Salg fra batteriet (eksperimentel, denne kanal og Deye via ESPHome).** Med *Må sælge fra batteriet* slået til skriver Wattlas også
`select.min_inverter_work_mode`: *Export First* i de halve timer, planen sælger, og ellers din egen tilstand (husket før første skrivning).
I Export First har det aktive program planens mål og effekt og de andre 0 W; tilstanden skrives altid før programmerne, når der stoppes, og
programmerne altid før tilstanden, når der startes. **Deye bruger programmets effekt i Export First som afladningsloft (målt, 1.1.3)**:
eksporten er effekten minus husets forbrug, så salget starter på planens eksport (ud over solen) plus huset og rettes efter den målte eksport. `grid_max_export_power`
(*Max Sell Power*) læses: Wattlas' eksportloft regnes aldrig højere, og er det over hovedsikringen, kommer der en reparation (Wattlas skriver det ikke).
Målt i december 2026 på én Deye (nat): effekten styrer salget, *Solar sell* fra stoppede
det ikke, `grid_max_export_power` på 20 kW var ikke bindende ved 1,5–3 kW (lavere ikke prøvet), og *Zero Export To CT* stoppede det inden for
et minut. Ikke målt: at salget stopper ved programmets SOC (dør Home Assistant, er værste fald inverterens egen *Battery → Low Batt* – sæt den, før
du slår salg fra batteriet til), at et program med 0 W ikke sælger, at andre tilstande end *Zero Export To CT*
stopper det, og opførslen med sol. Står inverteren i Export First uden Wattlas' salg (din egen eller en anden styrings), skriver Wattlas
hverken tilstanden eller sine normale programværdier: alle seks programmer får 0 W inden for få sekunder (mens Wattlas styrer og har
overtaget inverteren; i skygge skrives intet), og du får en reparation. Deye parallel kan ikke sælge fra batteriet (se dér) – der betyder
`switch.wattlas_batterisalg_aktiv` intet. Deye via ESPHome og SunMate: se nedenfor.

**Dine egne værdier tilbage (1.1.9).** Når Wattlas overtager, huskes netladningen i hvert program (også et ladevalg med generator),
netladestrømmen, programmernes SOC og effekt og solsalget, som de står i inverteren. Slår du styringen fra, skifter du til skygge, eller
giver nødstoppet inverteren tilbage, skrives de tilbage – solsalget og de netladninger, du selv havde slået til, til sidst. Wattlas regner
først inverteren for givet tilbage (og glemmer værdierne), når alle står, som du havde dem; ellers prøves der igen hvert minut. Kan én af
værdierne ikke læses, når Wattlas vil overtage, skriver Wattlas intet i inverteren, du får beskeden om opstartsfejl, og der prøves igen.
Mens Wattlas styrer, giver reguleringsvagten (når reguleringen står stille) selvforbrug som før – dine egne værdier kommer først, når
Wattlas giver inverteren tilbage. Har Wattlas allerede overtaget fra en ældre version, er
intet husket: så skrives selvforbrugets værdier som før (reserven og afladegrænsen), og solsalget slås til. Programmernes tider røres ikke.
Gælder også Deye i parallel, Deye via ESPHome og SunMate. Afprøvet i test – ikke på en rigtig inverter endnu.

## To Deye i parallel – eksperimentel

Til to ens Deye-hybrid-invertere i master/slave med fælles batteri, hver med sin egen Solarman-logger i ha-solarman.
Opsætningen spørger først efter masterens *PV power* (den, CT'erne/elmåleren sidder på) og derefter slavens.

- **Styring:** der skrives kun til masteren. Deye kopierer selv indstillingerne til slaven over parallelkablet (brugere
  fraråder at skrive til begge – det kan bringe dem ud af takt). Ladestrøm (A) og programmernes effekt (W) gælder pr. inverter,
  så masteren får halvdelen (rundet ned): summen bliver højst det, planen beder om.
- **Vagt:** følger slaven ikke masteren (tidsprogrammer, netladning, strøm) inden for 3 minutter, er styrekanalen ikke klar,
  og Wattlas holder op med at styre – så kan slaven ikke lade fra nettet på egen hånd uden fasegrænsen.
- **Målinger:** batteri og sol lægges sammen; SOC og spænding fra masteren (fælles batteri); nettet og de tre faser fra
  masterens CT'er (hele huset); husforbrug = net + sol + batteri. Køb/salg-tællere fra masteren.
- **Status:** kun *Normal*, når begge er det – en slave i fejl stopper styringen. Forbindelsen kræver begge. Slavens batterieffekt skal være
  meldt inden for 90 sekunder, ellers bruges målingerne ikke (1.1.2).
- **Omvendt strømtang:** viser husforbruget under −200 W, afvises målingerne efter 2 minutter og holdes ude, til der har været 15 minutter
  uden en negativ måling. Fordi master og slave læses hver for sig, kan en enkelt måling blive skæv – derfor starter de 2 minutter her
  først ved den anden negative måling i træk (1.1.2; ca. 10 sekunder langsommere end på de andre Deye-kanaler, hvor én måling starter dem).
  Det betyder også, at negative målinger, der kommer hver anden gang (aldrig to i træk), ikke afviser målingerne.
- Grænserne (maks. ladestrøm, netladestrøm) er summen af begge inverteres – sæt opsætningens tal for hele anlægget.
- *Ladet/afladet i dag* er summen af to dagstællere: nulstiller de to invertere ikke samtidig ved midnat, tæller *Historik* den, der
  nulstiller sidst, med to gange for den dag (regnet, ikke målt på rigtigt udstyr). Sol, køb og salg bruger totalerne og rammes ikke.
- Ikke kørt på et rigtigt parallelanlæg endnu – kør et døgn i skygge først, og hold øje med den første nat med styring: at begge invertere får de samme programmer, og at
  købet holder sig under fasegrænsen.
- **Intet salg fra batteriet (1.1.5: bevidst ikke bygget).** Salget ville skrive masterens *Work mode* og regne med, at Deye kopierer den til
  slaven, som programmerne. Det er ikke bekræftet for *Work mode*, og vagten giver slaven 3 minutter til at følge – står slaven i *Export
  First*, mens masteren er ude, sælger den med sine egne programværdier, og nødstoppets tjek ser kun masterens batteri. Det kræver en måling
  på et rigtigt parallelanlæg (slavens *Work mode* og batteri under et salg), før det bygges. Meld tilbage, hvis du har et.

## Deye via ESPHome – eksperimentel

Til Deye 3-fasede lavvolt-invertere med en ESP32 + RS485-modul direkte på inverterens Modbus-port, sat op med
[klatremis/esphome-for-deye](https://github.com/klatremis/esphome-for-deye) (bekræftet af forfatteren på SUN-12K-SG04LP3; 5–12 kW
SG04LP3 nævnes). Samme registre og samme styring som Deye-kanalen – bare uden Solarman-loggeren. Opsætningen spørger efter
*PV1 Power*; ESPHome-konfigurationens `device_type` (fx `sun12k`) er prefixet.

- Navnene skal være dem fra klatremis' konfiguration. Har du omdøbt sensorer, viser opsætningens tjek, hvilke der mangler.
- Tidsprogrammernes *charge enable* og *Time of Use* er kontakter i ESPHome (i Solarman valgmenuer) – kanalen bruger kontakterne.
- Ingen mikroinverter/GEN-port og ingen ekstra inverter. PV = summen af de *PVn Power*-sensorer, der findes (klatremis har
  PV1–PV2; har din inverter 3–4 MPPT'er, så tilføj PV3/PV4 i ESPHome med samme navnemønster).
- Husforbrug = *Load totalpower* + *Out-of-grid–total power* (belastningsudgangen + forbruget på nettets side – som Solarmans *Load Power*).
- Dagstællere for forbrug og batteri findes ikke i konfigurationen – Wattlas laver dem ud fra totalerne.
- Inverterforbindelsen følger målekildens livstegn (se næste punkt) – ikke hvornår *Running Status* sidst blev skrevet (1.1.1).
- **Livstegn:** ESPHome melder kun en måling til HA, når den ændrer sig – en flad måling (fx en CT på 0 W eller en stabil spænding)
  meldes ikke igen. Derfor godtager Wattlas ESPHome som målekilde, så længe den nyeste af de hurtige målinger er højst 90 s gammel:
  en enkelt måling må gerne stå stille. Står alle stille i over 90 s (ESP'en er gået i stå), eller er én utilgængelig, bliver
  målekilden *Ingen*, og Wattlas går til selvforbrug. Anbefalet: sæt `force_update: true` på *Total Grid Power*, *Load totalpower*,
  *External CT L1–L3* og *Grid Voltage L1–L3* i ESPHome-konfigurationen, så HA får hver måling, også når den er uændret.
- Kræver hardware (ESP32 + RS485-modul). Testet med HA's konfigurationstjek – **ikke** på en rigtig inverter.
- **Salg fra batteriet (1.1.1, eksperimentel, slået fra som standard):** som på Deye via Solarman (se dér), men gennem klatremis' valg
  *Limit control mode* = `select.<prefix>_limit_control_mode` (register 142, det samme som Solarmans *Work mode*): *Selling first* i de
  halve timer, planen sælger, ellers din egen tilstand (*Zero export to CT* eller *Zero export to load*, husket før første skrivning; kendes
  den ikke, bruges *Zero export to CT*). Indstillingen vises kun, når valget findes og har *Selling first*. Valget er ikke optimistisk i
  klatremis: HA viser først det nye valg efter næste aflæsning (`update_interval: 15sec`), så Wattlas venter op til 45 s på
  tilbagelæsningen (læser din ESPHome sjældnere end ca. hvert 40. sekund, fejler hvert salgsforsøg på tilbagelæsningen – sæt
  `update_interval` til højst 30 s) – og ser også først din egen *Selling first* efter næste aflæsning (så får programmerne 0 W). Tidsprogrammernes tal (*Time point n capacity/power*) vises derimod straks af ESPHome – det er ESPHome's egen visning,
  ikke en aflæsning – så salget bekræftes på den målte eksport (*Total Grid Power*, *Battery output power*), som på Solarman. Nødstoppet
  (HA kører, Wattlas er død) sætter tilstanden tilbage og bruger de samme to målinger. **Ikke prøvet på en rigtig inverter** – kun i test og
  en simuleret ESPHome-Deye. Sæt *Low Batt*, og meld tilbage.

## SunMate – ikke testet

Til dig, der i dag lader SunMate.IO pulse styre inverteren. Wattlas overtager styringen gennem SunMate-boksen. Prefix:
`min_sunmate`. Krav: SunMates *inverter control mode* = 2 (Home Assistant) og *Time of use* slået til.
SunMate har ikke dagstællere for køb, salg og forbrug. Dem laver Wattlas selv ud fra effekten (egne tællere – der lægges intet i din
konfiguration).

Kanalen er bygget ud fra en SunMate-opsætning, der kørte med Wattlas' forgænger, men den **er ikke testet** med denne version.
Følg den nøje den første dag, og meld gerne tilbage.

**Ingen nedtælling:** som Deye (se ovenfor). Går Home Assistant ned under netladning, bliver SunMates tidsprogram stående.

**Salg fra batteriet (1.1.1, eksperimentel, slået fra som standard, tallene antaget):** som på Deye via Solarman (se dér), men gennem
SunMates tal *workmode* (`number.<prefix>_workmode`, i SunMate *pulse_workmode*) – formentlig Deyes register 142 som tal: **0 = Selling first**
i de halve timer, planen sælger, ellers dit eget tal (1 = Zero export to load, 2 = Zero export to CT; husket før første skrivning, kendes det
ikke, bruges 2). **Tallene er antaget, ikke målt.** Det er et andet tal end *inverter control mode* (= 2, kravet ovenfor), som Wattlas ikke
rører. HA viser tallet som "0.0"/"2.0"; Wattlas sammenligner det som tal. Ligesom på ESPHome antages det, at det nye tal først vises efter
næste aflæsning, så Wattlas venter op til 45 s på tilbagelæsningen. Hvert salg bekræftes på den målte eksport (*grid out total power*,
*battery output w power*), ellers sættes dit tal tilbage, og du får en reparation; en 0, du selv sætter, mens *Må sælge fra batteriet* er slået til, giver programmerne
0 W (med indstillingen fra reagerer Wattlas ikke på tallet – at 0 er salg, er kun antaget). Nødstoppet
(HA kører, Wattlas er død) sætter tallet tilbage, før programmerne skrives, og bruger de samme to målinger. Indstillingen vises kun, når
tallet findes, og 0 ligger mellem dets min og max. **max sell power** (`number.<prefix>_max_sell_power`) skrives ikke (den ligger i
inverterens flash): står den lavt, begrænser den salget, og står den på 0, sælges der intet – så afvises salget på målingen. Ikke prøvet på
en rigtig inverter: sæt *Low Batt*, og meld tilbage.

## Huawei – ikke kørt i drift

Til Huawei SUN2000 hybrid-invertere (fx SUN2000-10KTL-M1) med LUNA2000-batteri og Huawei-elmåler (fx DTSU666-H),
tilsluttet direkte via [Huawei Solar](https://github.com/wlcrs/huawei_solar). Opsætningen spørger efter tre enheder:
inverteren (`…_input_power`), batterierne (`…_state_of_capacity`) og elmåleren (`…_active_power`). Standardnavnene
(`inverter`, `batteries`, `power_meter`) er udfyldt.

Krav:
- Huawei Solar sat op med *elevate permissions* (installatør-adgangskoden), så Wattlas kan skrive.
- Elmålerens **Phase A/B/C voltage** slået til under enheden *Power meter* – de er slået fra som standard.
- Valgfrit, men anbefalet: **BMS temperature** slået til under *Battery 1* (og *Battery 2*). Uden den kan Wattlas
  ikke advare om et for varmt batteri eller opladning i frost.
- Batteriets **Working Mode** = *Maximise self consumption*. I TOU eller *Fully fed to grid* følger batteriet ikke
  planen, og Wattlas styrer ikke (styrekanalen melder ikke klar).
- Kun én Modbus-forbindelse ad gangen: brug ikke andre værktøjer på inverteren samtidig.

Sådan styres anlægget:
- **Netladning:** `huawei_solar.forcible_charge` i 10 minutter ad gangen, fornyet hvert 5. minut, med *Charge from grid*
  slået til imens. Går Home Assistant ned, stopper ladningen af sig selv inden for 10 minutter. Bagefter slår Wattlas
  *Charge from grid* fra igen – kun efter sin egen ladning (i skygge eller med styringen fra røres din egen ikke).
- **Tidsprogrammer** findes ikke hos Huawei. Kanalen husker kernens seks programmer selv og bruger det aktive programs
  værdier: SOC er bundgrænse og mål for netladning, effekten er batteriets højeste afladeeffekt
  (`number.…_maximum_discharging_power`, 0 W = gem batteriet). Huaweis egen *End-of-discharge SOC* kan kun være 0–20 %,
  derfor bruges effekten.
- **Solsalg fra:** højst 0 W til nettet (`set_maximum_feed_grid_power`); **til:** den eksport, du har lov til (indstillingen
  *maks. eksport*).
- **Højvoltbatteri:** kernen regner i ampere ved et lavvoltbatteri. Kanalen bruger en fast beregningsspænding på 50 V
  (A × 50 = W), og strømgrænserne følger selv effekt-indstillingerne (W ÷ 50) – også når du ændrer dem senere. Appen viser derfor ikke batteriets spænding for Huawei.
- **Fortegn:** Huaweis elmåler er positiv ved salg og batteriet positivt ved ladning. Kanalen vender dem, så kernen får
  net positiv = køb og batteri positiv = afladning. Fasetallene er elmålerens udveksling pr. fase (inkl. batteriets ladning).
- Batteriets afladeeffekt ændres kun, mens Wattlas styrer. Din egen indstilling huskes første gang og sættes tilbage,
  når Wattlas holder op med at styre (styringen slået fra eller Wattlas fjernet). Har Wattlas selv stoppet salget (negativ pris), sættes det også tilbage til den tilladte eksport. Indtil Wattlas første gang
  stopper salget, røres inverterens salgsindstilling ikke.

Kanalen er bygget ud fra Huawei Solars kildekode og Huaweis Modbus-dokumentation og testet mod en simuleret Huawei.
Den **er ikke kørt på et rigtigt anlæg endnu**. Følg den nøje den første dag – især at batteriets fortegn passer
(lader det, skal *Charge/Discharge power* være positiv) – og meld gerne tilbage. Ikke understøttet endnu: SmartLogger,
1-fasede invertere og flere invertere.

### Med EMMA – eksperimentel, ikke kørt i drift

Har du en **EMMA** (Huawei Energy Management Assistant), sidder elmåleren på den, og EMMA bestemmer over batteriet.
Vælg *EMMA* i opsætningen og EMMA's **Feed in power**. Huawei Solar opretter to sæt målersensorer: den indbyggede måler
og en ekstern (DTSU) med `_2` bagpå. Sæt kun hak ved *ekstra elmåler*, hvis du faktisk har en DTSU – uden den viser de
to sæt det samme.

Forskelle fra udgaven uden EMMA:
- Fasetal og -spændinger, husforbrug, sol og salg til nettet læses på EMMA. Slå EMMA-målerens **Phase A/B/C active
  power** og **Phase A/B/C voltage** til – de er slået fra som standard.
- Salgsloftet sættes på EMMA. Kan din EMMA ikke begrænse salget, findes funktionen ikke i Huawei Solar, og *stop
  solsalg* er så ikke tilgængelig.
- EMMA's **ESS Control Mode** skal stå på *Maximum self consumption* eller *Third-party dispatch*. I TOU eller *Fully fed
  to grid* styrer Wattlas ikke.
- Batteriet styres som uden EMMA (tvungen opladning og afladeeffekt på batteriet).

**Salg fra batteriet (1.1.5, eksperimentel, slået fra som standard – begge udgaver):** Huawei har ingen arbejdstilstand. Wattlas' eget
valg `select.wattlas_huawei_salg` ("Normal"/"Sælg") er tilstanden, og kanalen oversætter "Sælg" til en **tvungen afladning**
(`huawei_solar.forcible_discharge`) med programmets effekt i 10 minutter ad gangen – fornyet hvert 5. minut og ved hver ændring, og stoppet
med `huawei_solar.stop_forcible_charge`. Effekten er batteriets afladning (som på Deye): eksporten er effekten minus husets forbrug, og
Wattlas retter den efter den målte eksport. Batteriets *Maximum discharging power* følger programmet (som i dag), så den ikke klemmer salget.
Netladning og salg er aldrig til samtidig. Dør Home Assistant, stopper batteriet selv inden for 10 minutter (**antaget** – samme nedtælling som
den tvungne ladning); kører Home Assistant, men Wattlas kan ikke indlæses, sender nødstoppet stoppet én gang. Antaget, ikke målt: at
tvungen afladning sender overskuddet ud på nettet (og ikke kun dækker huset), at *Maximum discharging power* og en lav salgsgrænse ikke
klemmer den (en grænse, der gør, fanges af bekræftelsen på målt eksport), og med EMMA, at EMMA tager imod ordren (*Maximum self consumption*
/ *Third-party dispatch*). Huaweis salgsloft (`set_maximum_feed_grid_power`) er Wattlas' solsalg og kan ikke læses tilbage – det indgår
ikke i eksportloftet. **Ikke prøvet på rigtig hardware** – kun i test (en falsk inverter efter integrationens kode) og i en test-Home Assistant mod en simuleret Huawei (med EMMA).

**Regnestykke-tjek (begge udgaver):** fortegnene er ikke bekræftet på et rigtigt anlæg, så Wattlas regner efter hvert
10. sekund. Uden EMMA: sol ind − batteriets ladning ≈ inverterens AC-effekt. Med EMMA: køb fra nettet + sol − batteriets ladning ≈
husforbrug, og de tre faser ≈ købet (EMMA's *Feed in power* er positiv ved køb – bekræftet på en EMMA-A02). Passer det ikke i 2 minutter i træk (Huawei Solar læser inverter, batteri og måler hver for sig, så et enkelt
skævt øjeblik er normalt), bruges målingerne ikke, og Wattlas styrer ikke. Det fanger et forkert
fortegn på batteriet (og med EMMA også på salg og faser) inden for et par minutter – men det erstatter ikke, at du selv
ser efter den første dag. Se `balance_ok` på `sensor.emhass_maalekilde`.

## Growatt – eksperimentel, ikke kørt i drift

Til trefasede Growatt-hybrid-invertere af typen GEN4 (fx MOD 5–10K TL3-XH, MID 15–30K TL3-XH) – fra 1.1.11 også trefasede GEN3 med VPP
(fx SPH 4000–10000TL3 BH-UP, se *Trefaset SPH* nedenfor) – med Growatt-elmåler og højvoltbatteri (fx ARK/APX), tilsluttet **lokalt** via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus)
(Modbus TCP eller RS485-adapter). Opsætningen spørger efter batteriets SOC (`sensor.<navn>_battery_soc`); navnet på
solax_modbus-forbindelsen er prefixet for alle entiteter.

Forudsætninger:
- Lokal forbindelse. **Growatts sky virker ikke:** den opdaterer hvert 5. minut, og fasegrænsen kræver målinger, der
  højst er 90 sekunder gamle.
- **Kun solax_modbus.** Andre Growatt-integrationer (fx Growatt Modbus fra 0xAHA) har andre navne på entiteterne og kan ikke bruges med denne kanal.
- Har din dongle en lokal Modbus TCP-port, vælger du Modbus TCP i solax_modbus og skriver donglens adresse. Ellers bruger du en RS485-adapter. Ingen af delene er prøvet med Wattlas.
  Styres inverteren også fra Growatts app eller sky, kan den skrive oven i Wattlas: der må kun være én, der styrer.
- **MOD TL3-HU:** brugere melder, at den har de samme VPP-registre. solax_modbus (2026.12.01) genkender den på serienummeret (fx EGR… for 15 kW) eller firmwaren (DO1…) og laver kun VPP-entiteterne, når inverteren melder VPP-protokol 2.05 eller nyere (register 30099 ≥ 205). Brugere melder 205 efter firmware DOAA07/ZBDC20; ældre firmware kan give en lavere værdi, og så findes *VPP Remote Control* ikke, og kanalen bliver ikke klar. Prøvet i en test-VM med den rigtige solax_modbus mod en falsk MOD 15KTL3-HU (også med en langsom dongle, der taber svar), ikke på en rigtig HU.
- *VPP Status* = *Enabled* i solax_modbus (Growatts tilladelse til fjernstyring, register 30100).
- **Slå Growatts egen AI-styring (*Smart AI*) fra, før du lader Wattlas styre.** En ejer af en SPH 10000 oplyser, at den lader og holder batteriet, selv om
  *VPP Remote Control* står på *Disabled*. Wattlas kan derfor ikke se, at den kører, og advarer ikke om den.
- Trefaset inverter (X3). Enfasede MIN TL-XH understøttes ikke; enfaset SPH og SPF har hver sin kanal (nedenfor).
- Prøvet mod solax_modbus 2026.11.04 i test. **solax_modbus 2026.12.01** gav VPP-entiteterne nye nøgler: efter en opdatering får de nye
  ofte et andet entity_id (fx `..._2`), og de gamle står som utilgængelige. Wattlas (1.1.9) finder de nye i samme forbindelse som batteriets
  SOC og bruger de gamle, så længe de lever. Det samme gælder, hvis de styrende entiteter har fået et andet navn end dine sensorer, fx med et ekstra
  `inverter_` (1.1.11): du behøver ikke omdøbe dem. I 2026.12.01 laves VPP-entiteterne kun, når inverterens VPP-protokol er 2.05 eller nyere, og
  ifølge solax_modbus' kode findes *Grid Export Limit* ikke på sådan en inverter – så kan Wattlas ikke slå solsalget fra (ikke rettet endnu).
  Flere brugere melder, at VPP-entiteterne står som *unknown* på en MOD 10KTL3-XH med 2026.12.02 (fejlen var åben hos solax_modbus 28/12 2026). Så
  kan Wattlas ikke styre den. Med 2026.11.04 virker de hos en bruger med samme model.

Sådan styres:
- **Netladning** = Growatts VPP-fjernstyring (*VPP Remote Control*, *VPP Power* i %, *VPP Time*). Wattlas skriver en
  nedtælling på 10 minutter og fornyer den hvert minut – går Home Assistant ned, går inverteren selv tilbage til normal drift.
  *VPP AC Charge Max Power 2* sættes til den ønskede netladeeffekt som loft, og *VPP Power* rundes **ned** i trin på 5 %
  af din maks. ladeeffekt. Ingen af disse registre gemmes i inverterens hukommelse, så hyppige skrivninger slider ikke.
  Står *VPP Allow AC charging* på *Disabled*, slår Wattlas den til ved første netladning eller første hvil og sætter den tilbage til *Disabled*, når Wattlas
  holder op med at styre (også nødstoppet). Står den på *Enabled*, røres den ikke. Kan den ikke læses, lades der ikke fra nettet (1.1.9).
- **Gem batteriet** (batteriet skal hverken lade eller aflade) = *VPP Power* 1 % med *VPP AC Charge Max Power 2* på 0,2 kW og *VPP Allow AC charging*
  på *Enabled* (1.1.17). Før var det 0 %, men en ejer af en MOD 10KTL3-XH har målt, at inverteren så går i *Grid First*, aflader 370–430 W og
  sælger det, også med eksportgrænsen på 0 %. De nye tal har en ejer af en MOD 8KTL3-XH med APX-batteri brugt i en uge: batteriet lå mellem −5 og
  +15 W, og med sol ladede det ca. 185 W. Med 0,1 kW afladede det stadig 80 W. Gennem Wattlas er det kun set i korte minutter på en MOD 10KTL3-XH
  med ca. 20 kWh batteri: 0–500 W afladning. Om 0,2 kW er nok til så stort et batteri, vides ikke. Dit eget loft huskes, før det
  ændres første gang, og sættes tilbage, når Wattlas slipper inverteren. Viser inverteren loftet som 0, før Wattlas ændrer det, kender Wattlas ikke dit rigtige tal: så husker den 0, og du skal
  selv sætte loftet bagefter. Mens Wattlas styrer, bliver Wattlas' tal stående.
  Går Home Assistant ned imens, slipper inverteren batteriet efter 10 minutter, men loftet og *VPP Allow AC charging* står, til Home Assistant kører igen.
  Findes loftet ikke (trefaset GEN3), kan det eller *VPP Allow AC charging* ikke læses, eller fejler skrivningen, bruges 0 % som før. Hos en ejer
  af en MOD 10KTL3-XH vises loftet som 0 kW, lige efter det er sat. Fra 1.1.18 bliver Wattlas på 1 % alligevel og sender loftet igen hvert minut
  (det gemmes ikke i inverteren). Før skiftede hvilet mellem 1 % og 0 % hvert 11. minut.
- Hvilet stopper også solladning, så med soloverskud (over 200 W) får inverteren lov at køre selv i stedet – overskuddet lades, intet aflades.
  Den hviler først igen, når overskuddet har været væk i 5 minutter (1.1.17), så skyer ikke skifter tilstanden hele tiden. Imens kan batteriet dække
  huset. Mangler huset over 1000 W, eller er batteriet nede på programmets SOC (reserven eller planens mål), hviler batteriet med det samme.
  Growatt kan ikke begrænse afladningen til et bestemt antal W: et program med effekt over 0 W betyder fri afladning.
- **Sælg solen først** (1.1.17, eksperimentel, standard fra) = samme hvil, mens der er soloverskud. En ejer af en MOD 10KTL3-XH har
  målt, at solen sendes ud, når batteriet bremses (5 % gav 303 W til batteriet og ca. 3,4 kW til nettet). Gennem Wattlas er det ikke prøvet.
- **Tidsprogrammer** findes ikke hos Growatt. Kanalen husker kernens seks programmer selv (som Huawei-kanalen).
- **Solsalg fra** = *Grid Export Limit* sættes til 0 %, din egen grænse huskes og sættes tilbage. Virker kun, hvis
  eksportbegrænsning (*Limit Grid Export*) allerede er slået til med måleren – ellers rører Wattlas den ikke.
- **Højvoltbatteri:** fast beregningsspænding 50 V som Huawei-kanalen. Growatt melder ikke batteriets maks. effekt, så
  kanalen bruger dine indstillinger for maks. lade- og afladeeffekt. Den faste spænding er kun til Wattlas' egen regning; en ejer med et batteri på
  ca. 709 V oplyser, at det ikke giver problemer.
- **Fasegrænse uden fasetal:** Growatts elmåler giver kun summen. Kanalen melder den værste fase, der kan opstå – hele
  huset på én fase og inverteren fordelt ligeligt på tre: `(2 × husforbrug + net) / 3`. Netladningen holdes derved under
  `3 × (fasegrænse × V − husforbrug)`. Det er forsigtigt (der lades mindre, end der måske er plads til), men aldrig for
  meget, så længe inverteren er symmetrisk trefaset.
  Fra 1.1.16: har elbil-laderen selv målt, at bilen lader på tre faser (OCPP med strøm pr. fase eller Easees *Current*, højst 2 minutter
  gammelt, og laderprøven har vist, at laderen sidder i husets måling), regnes bilen ligeligt på tre faser: `(2 × husforbrug + net − 2 × bil) / 3`. Bilen er højst det mindste af bilens måling, laderens
  egen effekt og husets forbrug. Ellers som ovenfor.
  Laderen melder typisk hvert minut. Falder husets forbrug, regnes faldet som bilen, der holder op, til laderen har meldt to nye tal.
  Kendt begrænsning: når Wattlas selv styrer bilen, kan ordren gå op og ned, fordi laderens tal kommer efter husets måling. Det giver mindre
  strøm, aldrig mere, og bilen lader omtrent som før 1.1.16.
- **Kommando-tjek:** beder Wattlas om ladning, men batteriet aflader, lades der tydeligt fra nettet, uden at elmåleren
  viser køb (måler mangler eller sidder forkert), eller lades der mere fra nettet end bedt om (+25 % + 300 W – fx hvis
  loftet *VPP AC Charge Max Power 2* ikke virker på din model), bruges målingerne ikke efter 2 minutter i træk, og
  Wattlas styrer ikke.

- **Salg fra batteriet (1.1.3, eksperimentel, slået fra som standard):** *VPP Power* negativ (afladning) i trin på 5 % af din maks.
  afladeeffekt, rundet ned, med samme nedtælling på 10 minutter. At negativ *VPP Power* aflader til nettet, står i tredjeparts
  dokumentation af Growatts protokol – **ikke** i solax_modbus' kode. En ejer af en SPH 10000TL3 BH-UP oplyser, at en prøve i hånden med −5 % gav
  ca. 510 W fra batteriet og salg til nettet, og at inverteren selv gik tilbage, da tiden udløb. Gennem Wattlas er det **ikke prøvet** på en rigtig Growatt. Hvert salg bekræftes på den målte eksport;
  ellers stoppes det, og du får en reparation. Under programmets mål sælges der ikke. **Sæt *maks. afladeeffekt* til inverterens
  størrelse (fx 10000 W på en MOD 10KTL3-XH), når du bruger salg:** 100 % i *VPP Power* ser ud til at være inverterens størrelse, ikke din indstilling. En
  ejer af en MOD 10KTL3-XH oplyser, at 10 % i hånden gik mod ca. 1 kW ladning fra nettet. I simulatoren giver et forkert tal dette:
  - For lavt (5000 W på en 10 kW-inverter): batteriet aflader op til det dobbelte af det, Wattlas beder om, og effekten springer op og ned under hele salget.
  - For højt (17000 W på en 10 kW-inverter): batteriet giver for lidt. Ved et lille salg kan det være mindre end husets forbrug, så der købes strøm imens.
    Wattlas stopper forsøget efter ca. 2 minutter og prøver igen næste halve time, højst tre gange i træk.
- **Dækker batteriet kun huset** (planen hverken sælger eller lader fra nettet), slår Wattlas fjernstyringen fra, og inverteren kører sin egen drift.

- **Trefaset SPH (GEN3) med VPP (1.1.11, eksperimentel):** findes *VPP Status* i solax_modbus og kan sættes til *Enabled*, bruges denne kanal,
  ikke *Growatt SPH*. solax_modbus kalder husets og nettets effekt noget andet end på GEN4 (*Total House Load*, *AC Power to User Total* og
  *AC Power to Grid Total*). Wattlas finder dem selv i samme forbindelse som batteriets SOC, når de er slået til.
  - Bygget efter solax_modbus **2026.11.04**. I den nyeste kode (2026.12.01) findes *VPP Allow AC charging* ikke på en GEN3, og så kan kanalen ikke
    bruges: opsætningen melder, at den mangler, og en kanal, der allerede kører, stopper og går i selvforbrug.
  - Har solax_modbus ikke *VPP AC Charge Max Power 2* på din model (som i 2026.11.04), er der intet loft i kW for ladning fra nettet. 100 % i *VPP Power* ser ud til at være
    inverterens mærkeeffekt (prøven ovenfor). Ved ladning oplyser en ejer af en SPH 10000, at +5 % i hånden gav ca. 490 W. Procenten regnes derfor af mindst 10 kW: der lades aldrig mere fra nettet, end
    Wattlas beder om, men en mindre SPH lader langsommere, end den kunne. Salget regnes på samme måde. Kommando-tjekket ovenfor gælder også her.
  - Simuleret, også med en inverter, der først starter fjernstyringen, når *VPP Time* skrives, mens *VPP Remote Control* er slået til. **Ikke kørt gennem Wattlas på en rigtig trefaset SPH.**

Kanalen er bygget ud fra Growatts VPP-protokol (V2.05) og solax_modbus' kildekode og afprøvet med HA's
konfigurationstjek og regnestykke-tests – **ikke** på en rigtig Growatt. Hold øje med den første nat: at batteriet lader
ved netladning, at *VPP Remote Control* slås fra igen bagefter, og at købet ikke overstiger din fasegrænse.

## Growatt SPH – eksperimentel, ikke kørt i drift

Til Growatts enfasede hybrid-invertere med 48 V-batteri (SPH 3000–6000 TL BL/BH og lignende, i solax_modbus "GEN3"), tilsluttet
**lokalt** via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus) (prøvet mod 2026.11.04). Opsætningen spørger efter
batteriets SOC (`sensor.<navn>_battery_soc`). **Wattlas starter i skygge** med denne kanal: den planlægger og viser, men skriver intet,
før du selv slår skygge fra (én gang ved opsætningen – ikke ved hver genstart).

Forudsætninger:
- Lokal forbindelse (ikke Growatts sky).
- Slå sensoren *RTC* til i solax_modbus (den er slået fra som standard). Går inverterens ur mere end 5 minutter forkert, er kanalen ikke
  klar – tryk *Sync RTC*.
- *Battery First Time 1–6* og *Grid First Time 1–6* skal stå på *Disabled*. Wattlas bruger *Time 1* selv; dine egne tidsplaner ville
  kæmpe mod Wattlas' styring. Brug Growatts app eller solax_modbus til at slå dem fra, før du slår styringen til.

Sådan styres (SPH har **ingen nedtælling** som VPP – tidsvinduet er nedtællingen):
- **Netladning** = *Battery First Time 1* med *Battery First Charge From Grid* = *Enabled*, *Battery First Charge Rate* i % af din maks.
  ladeeffekt (hele 10 %, rundet ned) og *Battery First Maximum SOC* = programmets mål.
- **Gem batteriet** = *Battery First Time 1* uden ladning fra nettet (i Battery First aflader batteriet ikke – antaget).
- **Salg fra batteriet (eksperimentel, slået fra som standard)** = *Grid First Time 1* med *Grid First Discharge Rate* i % af din maks.
  afladeeffekt og *Grid First Battery Minimum SOC* = planens mål (inverterens eget stop, aldrig under reserven).
- **Ellers** er vinduerne slået fra, og inverteren kører *Load First* som normalt.
- **Kort tidsvindue:** start = 5 min før nu (rundet ned til halve timer), slut = nu + 90 min, fornyet, når der er under 30 min tilbage.
  Går Home Assistant ned, stopper inverteren selv inden for 1½ time. **Er Home Assistant nede i flere døgn, gentager inverteren vinduet hver
  dag i samme tidsrum** (Growatts vinduer har ingen dato) – lad og salg stopper dog ved stop-SOC'en.
- **Få skrivninger:** registrene gemmes i inverterens hukommelse (flash). Wattlas skriver kun ved forskel, raterne i hele 10 %, op højst
  hvert 3. minut (ned med det samme), skifter højst hvert 10. minut mellem gem og fri, og **højst 40 skrivninger pr. døgn** – derefter
  startes eller fornyes intet før midnat (vinduerne slås fra; et stop skrives altid).
- **Dine egne værdier** (de to rater, de to SOC-grænser og *Charge From Grid*) huskes, når Wattlas overtager, og sættes tilbage, når Wattlas
  slipper – også af nødstoppet, hvis Wattlas ikke kan indlæses. Start- og sluttiden i *Time 1* gives ikke tilbage (vinduet er slået fra).
- **Solsalg fra** = *Grid Export Limit* 0 % som Growatt-kanalen (kun når *Limit Grid Export* allerede er slået til).
- **Enfaset:** kernens fasegrænse regner med tre faser. Kanalen melder derfor den værste fase, der kan opstå (hele nettet, hele huset eller
  hele inverterens effekt på én fase), på alle tre – altid som køb, også når der sælges (forsigtigt: fx får forbrugerne og varmtvandet
  mindre plads, mens solen sender ud) – og netladningen holdes under pladsen på én fase, også når husets forbrug stiger undervejs:
  `(fasegrænse × netspænding − husforbrug) × 0,9 ÷ 50 V`.
- **Kommando-tjek** som Growatt: aflader batteriet under Wattlas' netladning, eller lades der mere fra nettet end bedt om, bruges målingerne ikke.

Raterne er i % af *din* maks. lade-/afladeeffekt – sæt dem til inverterens rigtige maksimum (er de lavere, lader/sælger SPH mere end
planlagt, til reguleringen har rettet det).

**Antaget, ikke målt:** at Battery First ikke aflader, at Grid First sender til nettet og stopper ved stop-SOC'en, at 100 % i raterne er din
maks. effekt, og at SPH tager imod tidsvinduerne som enkelte registre. Er din SPH **trefaset** og har VPP (*VPP Status* findes og kan sættes
til *Enabled*), så brug Growatt-kanalen i stedet – den har inverterens egen nedtælling på 10 minutter. En enfaset SPH med VPP passer ikke til den
kanal, som kræver spænding på tre faser.

## SolaX – eksperimentel, ikke kørt i drift

Til trefasede SolaX-hybrider af generation 4 (X3-Hybrid G4) med SolaX-elmåler, tilsluttet **lokalt** via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus)
(Modbus TCP eller RS485). Opsætningen spørger efter batteriets SOC (`sensor.<navn>_battery_capacity`); navnet på
solax_modbus-forbindelsen er prefixet for alle entiteter.

Forudsætninger:
- *Grid Voltage L1–L3* skal slås til i solax_modbus (de er slået fra som standard). Uden dem mangler fasespændingerne.
- Fjernstyringen *Remotecontrol (mode 1)* skal findes i solax_modbus (G4 eller nyere).

Sådan styres:
- **Netladning** = *Remotecontrol Power Control (mode 1)* = *Enabled Power Control* med den ønskede effekt fra nettet
  (*Remotecontrol Active Power*, hele 100 W, aldrig over din maks. ladeeffekt). Kommandoen gentages af solax_modbus selv
  (*Autorepeat Duration* 10 min) og fornyes hvert minut – går Home Assistant ned, går SolaX tilbage til egen drift.
  Registrene gemmes ikke i inverterens hukommelse, så hyppige skrivninger slider ikke.
- **Gem batteriet** = *Enabled No Discharge*. solax_modbus lader med vilje batteriet aflade ca. 150 W i den tilstand. Bruges
  kun uden soloverskud (under 200 W) – med overskud kører inverteren selv, så solen kan lade.
- **Sælg solen først** (1.1.17, eksperimentel, standard fra) = *Enabled Feedin Priority*: solen sendes ud, og batteriet lades ikke. Giver solen
  mindre, end huset bruger, dækker batteriet resten, til Wattlas skifter (højst et minut). *Duration* sættes til 20 s som ved salg. Læst i solax_modbus' kode, ikke målt.
- **Fri** = fjernstyringen *Disabled* (kun Wattlas' egen – har du selv slået den til, røres den ikke).
- **Solsalg fra** = *Export Control User Limit* 0 W; din egen grænse huskes og sættes tilbage.
- **Højvoltbatteri:** fast beregningsspænding 50 V som Huawei-kanalen.
- **Fortegn:** solax_modbus melder elmåleren positiv ved salg og *Battery Power Charge* positiv ved ladning; kanalen
  vender dem til kernens retning. Elmåleren giver hver fase, så fasegrænsen får rigtige tal.
- **Kommando-tjek:** som Growatt – aflader batteriet, mens der bedes om ladning, eller lades der mere fra nettet end bedt,
  bruges målingerne ikke efter 2 minutter, og kanalen spærres i 1 time.

- **Salg fra batteriet (1.1.5, eksperimentel, slået fra som standard):** Wattlas' eget valg `select.wattlas_solax_salg` ("Normal"/"Sælg")
  er tilstanden; kanalen oversætter "Sælg" til *Enabled Battery Control* med *Remotecontrol Active Power* = −programmets effekt (hele 100 W,
  højst din maks. afladeeffekt). I solax_modbus' kode er det batteriets effekt (inverterens effekt = målet − solen); den klemmer selv eksporten
  ved *Export Control User Limit* og afladningen ved *Selfuse Discharge Min SOC*. Samme 10 minutters autorepeat som netladningen; under salg
  sætter Wattlas *Remotecontrol Duration* (så længe SolaX selv holder hver kommando – et lokalt tal i solax_modbus, standard 20 s, op til 8 t)
  til 20 s, så et salg stopper ca. 20 s efter, at Home Assistant er død. Findes tallet ikke (ældre solax_modbus), sælges der ikke. Antaget, ikke målt: at afladningen går ud på
  nettet, og at *Enabled Battery Control* virker på din model. *Export Control User Limit* er Wattlas' solsalg, ikke et selvstændigt salgsloft
  (står den lavt, fanges det af bekræftelsen på målt eksport). **Ikke prøvet på rigtig hardware** – kun i test (en falsk inverter efter integrationens kode) og i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter.

Afprøvet i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter (hele kæden: priser, plan,
netladning, fasegrænse, genstart) – **ikke** på en rigtig SolaX.

## Sofar – eksperimentel, ikke kørt i drift

Til trefasede Sofar HYD-hybrider (fx HYD 5–20KTL-3PH) via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus). Opsætningen spørger efter
`sensor.<navn>_battery_capacity_total`.

Overtager Wattlas, sender den en timeout på 10 minutter (*Return to Previous Mode*) til inverteren, vælger *Passive Mode* og
fornyer sine tal hvert minut. Slippes styringen – eller går Home Assistant ned – løber timeouten ud, og Sofar går selv tilbage
til den tilstand, den stod i før (fx Self Use). Uden for styringen og i skygge skriver Wattlas intet. Har du din egen
Passive-timeout i inverteren, erstattes den.

Sådan styres (tre tal med *Passive: Update Battery Charge/Discharge*):
- **Netladning** = mindst den bedte effekt ind i batteriet (solen tæller med), højst din maks. ladeeffekt; net-mål 0 W.
- **Gem batteriet** = batteriet må lade, ikke aflade.
- **Fri** = som Self Use: lade og aflade frit inden for dine maks.-effekter.
- **Solsalg fra** = *FeedIn: Maximum Power* 0 W (med *FeedIn: Update*). Kræver, at du har valgt *FeedIn: Limitation Mode*
  og *FeedIn: Maximum Power* i solax_modbus (de er tomme i en ny installation) – ellers rører Wattlas den ikke.
- **Fortegn er antaget:** solax_modbus dokumenterer ikke retningen på *Active Power PCC* og *Battery Power Total* (kW).
  Kanalen antager salg og ladning positive og tjekker det: sol + afladning + køb skal give husets forbrug, og faserne skal
  summe til totalen. Passer det ikke i 2 minutter, bruges målingerne ikke, og Wattlas styrer ikke.

- **Salg fra batteriet (1.1.5, eksperimentel, slået fra som standard):** Wattlas' eget valg `select.wattlas_sofar_salg` ("Normal"/"Sælg")
  er tilstanden; kanalen oversætter "Sælg" til Passive-tallene [net-mål 0, mindste = største = −programmets effekt]: batteriet låses til at
  aflade netop effekten (huset først, resten ud på nettet), så net-målets ukendte fortegn ikke kan flytte det. Fornyes hvert minut; dør Home
  Assistant, går Sofar tilbage efter sin timeout (10 min). Nødstoppet sender "fri" – også når et salg med hele afladeeffekten allerede har
  det mindste tal på −afladeeffekten. Fortegnet følger solax_modbus' vejledning for Sofar (*Passive: Minimum/Maximum Battery Power*: positiv
  = ladning, negativ = afladning). **Ikke målt:** at afladningen går ud på nettet (et forkert fortegn ville lade fra nettet: det fanges af
  bekræftelsen på målt eksport og fasegrænsen). *FeedIn: Maximum
  Power* er Wattlas' solsalg, ikke et selvstændigt salgsloft. **Ikke prøvet på rigtig hardware** – kun i test (en falsk inverter efter integrationens kode) og i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter.

Afprøvet i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter (hele kæden,
forkerte fortegn, timeout, genstart) – **ikke** på en rigtig Sofar.

## Solis – eksperimentel, ikke kørt i drift

Til trefasede Solis-hybrider med Solis-elmåler via [solax_modbus](https://github.com/wills106/homeassistant-solax-modbus), plugin *Solis FB00*, hvor inverteren kan
*Remote Dispatch* (*Remote Dispatch Function Version* 1 eller mere – den bruger opsætningen også til at finde prefixet).

Sådan styres (*Remote Dispatch*: registrene ligger kun i inverterens arbejdshukommelse, og hver kommando udløber efter
*Dispatch Failsafe Interval*, som kanalen sætter til 5 minutter):
- **Netladning** = *Battery Charge* med positiv effekt og netladning *Allow*.
- **Gem batteriet** = *Battery Hold* (hverken ladning eller afladning). Kun uden soloverskud – ellers egen drift.
- **Sælg solen først** (1.1.17, eksperimentel, standard fra) = *Battery Hold*, mens der er soloverskud. At solen så sendes ud, er antaget, ikke målt.
- **Fri** = *Disable Remote Dispatch* (kun Wattlas' egen).
- Start: *Prepare Remote Dispatch*, 2 sekunder, så *Apply Remote Dispatch*. *Apply* fornyes hvert minut, *Prepare*
  hvert 10. minut, ved Home Assistant-start og når målingerne modsiger ordren (inverteren er genstartet). Går Home Assistant ned, udløber kommandoen, og Solis kører sin egen tilstand.
- Kun de tilstande, solax_modbus selv har set virke på en rigtig Solis (*Battery Charge*, *Battery Hold*, *Disable*).
  solax_modbus har kun prøvet Remote Dispatch på én enfaset Solis – om din model og firmware gør det samme, ses først i drift.
- **Solsalg fra** = *Backflow Power* 0 W (højst 9900 W); din egen grænse huskes. Kræver, at *Backflow Power Switch* står
  på *On …*. Grænsen gemmes i inverterens hukommelse og skrives kun ved skift.
- **Fortegn:** batteriet læses som to positive tal (*Battery Input/Output Energy*), så dets retning er sikker. Elmålerens
  retning (*Meter Active Power Total*, kW) er antaget og tjekkes med samme regnestykke som Sofar; husforbruget er *House
  Load* + *Bypass Load* (nødstrømsudgangen). Kommando-tjekket fra SolaX gælder også.

- **Salg fra batteriet (1.1.5, eksperimentel, slået fra som standard):** Wattlas' eget valg `select.wattlas_solis_salg` ("Normal"/"Sælg")
  er tilstanden; kanalen oversætter "Sælg" til *Battery Charge* med **negativ** *Dispatch Power* (= batteriets afladning, hele 100 W, højst
  din maks. afladeeffekt og 24000 W), *Dispatch SOC Minimum* = programmets mål (inverterens eget stop) og netladning *Disallow*. Samme
  Prepare/Apply og 5 minutters failsafe som netladningen – dør Home Assistant, udløber salget selv. Netladningens "fra" stopper ikke salget
  (det er også *Battery Charge*). I solax_modbus' kode giver negativ effekt afladning/eksport, set virke af en tredjepart på én enfaset Solis
  – **ikke af os**. Antaget: at afladningen går ud på nettet, og at Solis stopper ved *Dispatch SOC Minimum*. *Backflow Power* er Wattlas'
  solsalg (gemt i inverteren) og skrives aldrig af salget. **Ikke prøvet på rigtig hardware** – kun i test (en falsk inverter efter integrationens kode) og i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter.

Afprøvet i en test-Home Assistant med den rigtige solax_modbus (2026.11.04) mod en falsk inverter (hele kæden,
forkerte fortegn, failsafe, genstart af inverter og Home Assistant) – **ikke** på en rigtig Solis.

## Growatt SPF – eksperimentel, ikke kørt i drift

Til Growatts off-grid-invertere (enfaset, 48 V, fx SPF 5000 ES), der er koblet til **Solar Assistant**. Wattlas bruger Solar
Assistants MQTT-emner direkte (`solar_assistant/…`), så det er ligegyldigt, hvad entiteterne hedder i Home Assistant.

Forudsætninger:
- *MQTT*-integrationen i Home Assistant får Solar Assistants emner (forbundet til Solar Assistants MQTT eller til en broker, den
  sender til). Opsætningen lytter efter dem.
- I Solar Assistant: *Configuration → MQTT Broker → Allow setting changes* slået til. Ellers afvises alt, hvad Wattlas sender.
- Kun én inverter (`inverter_1`).

Sådan styres:
- **Netladning** = output *Utility first*, lader *Solar and utility simultaneously* og *Max grid charge current* i hele 10 A,
  aldrig over det, inverterens net-indgang har plads til (fasegrænse × V − forbruget).
- **Gem batteriet** = output *Utility first*, lader *Solar only*. Kun uden soloverskud (under 200 W).
- **Fri** = output *Solar/Battery/Utility*, lader *Solar only*.
- **Slippes styringen**, sættes dine egne tre værdier fra før tilbage.
- **Sjældne skrivninger:** SPF gemmer indstillingerne i hukommelsen, som slides. Strømmen hæves højst hvert 3. minut, gem og
  fri skifter højst hvert 10. minut, og efter 40 skrivninger på et døgn startes ingen ny netladning før midnat. Stop, lavere strøm og
  tilbagelevering er altid tilladt.

Begrænsninger – læs dem, før du slår styringen til:
- **Ingen nedtælling.** Går Home Assistant eller Solar Assistant ned under netladning, lader inverteren videre med den sidste strøm,
  til batteriet er fuldt. Ved en planlagt genstart af Home Assistant slår Wattlas sin netladning fra først og sender "Solar only" til
  laderen (1.1.2, én skrivning). Det er et bedste forsøg: lukker Solar Assistants forbindelse (MQTT) først, når ordren ikke frem, og
  inverteren lader videre, til Home Assistant er oppe igen.
- **Fasegrænsen gælder kun inverterens egen net-indgang.** Wattlas kan ikke se husets andre forbrug på samme fase. Sæt den derfor til
  det, den gruppe kan tåle.
- **Intet salg.** Off-grid sælger ikke – heller ikke fra batteriet: *Må sælge fra batteriet* findes ikke for SPF (kanalen har intet
  salgsvalg, og planen låses som altid). Planen regner stadig med salgspriser. Sæt *elselskabets gebyr ved salg* til fx 5 kr./kWh i
  opsætningen, så planen ikke sparer solen op til et salg, der ikke kan ske.
- **Valgteksterne er ikke bekræftet på en SPF.** Hedder de noget andet på din model, afviser Solar Assistant dem, og kanalen melder sig
  ikke klar efter 3 minutter (se `sensor.min_spf_svar`).

Afprøvet i en test-Home Assistant med en rigtig MQTT-broker mod en **falsk** Solar Assistant (hele kæden, fasegrænse, afviste ordrer,
død Solar Assistant, forkert fortegn, genstart) – **ikke** på en rigtig SPF eller Solar Assistant.

## SonnenBatterie – eksperimentel, ikke kørt i drift

Bidrag fra [hornbech](https://github.com/hornbech). Til SonnenBatterie med det lokale API v2 (firmware 1.40 eller nyere) –
ingen anden HA-integration: Wattlas læser og styrer selv batteriet gennem API'et. Kræver, at
**JSON API for Reading** og **JSON API for Writing** er slået til i batteriets dashboard under *Software-Integration*.
Adresse og token indtastes i opsætningen (den tjekker, at batteriet svarer) og gemmes dér – de skrives ikke i nogen fil.
Får batteriet en ny adresse eller et nyt token, rettes det under *Konfigurer → SonnenBatterie* (Wattlas beder om en genstart bagefter).

- **Netladning:** manual mode (`EM_OperatingMode=1`) med et ladnings-setpoint i W: Wattlas skriver strøm i A, kanalen ganger
  med batterispændingen (Ubat) og sender W til `POST /api/v2/setpoint/charge/{W}`. Når netladningen slås fra, ryddes
  setpointene, og batteriet går i selvforbrug (`EM_OperatingMode=2`).
- **Tidsprogrammer** p1–p6 findes ikke i Sonnens API: kontakterne og program-SOC/-effekt huskes kun i Home Assistant,
  og Wattlas stopper selv ladningen ved programmets mål-SOC. Derfor virker *gem batteriet* ikke – uden netladning kører
  batteriet altid selvforbrug.
- **Solsalg kan ikke styres** (fw 1.40.5 har ingen feed-in-nøgle). Kontakten skifter, men batteriet påvirkes ikke.
- **Omvendt måler:** viser husforbruget under −200 W i to målinger i træk, afvises målingerne 2 minutter senere og holdes ude, til der har
  været 15 minutter uden en negativ måling (1.1.2: én enkelt skæv måling starter ikke uret – heller ikke negative målinger, der kun kommer
  hver anden gang).
- **Fasegrænse:** batteriet måler kun husets forbrug pr. fase, ikke nettet, og Sonnen eco er enfaset (kernens fasebudget regner
  med en trefaset inverter). Kanalen sætter derfor netladestrømmens maks. til det, den værste fase har plads til:
  (fasegrænse × V − husets forbrug på fasen) × 0,95 / batterispændingen – uden fradrag for sol. Forsigtigt, men aldrig for meget.
- **Din egen driftstilstand** (fx tidsplan eller backup) huskes, når Wattlas overtager, og batteriet sættes i selvforbrug, så
  dets egen tidsplan ikke arbejder imod planen. Når Wattlas slipper – også efter nødstoppet – får batteriet din tilstand tilbage
  (fundet i drift af hornbech). 1.1.9: også manual mode (1) – setpointene ryddes dog (dine egne kendes ikke). Manual mode huskes først, når
  batteriets status er læst mindst 10 s efter, at Wattlas sidst slap (statussen læses kun hvert 5. s). En ukendt tilstand giver selvforbrug.
- **Går Home Assistant ned under netladning,** bliver batteriet i manual mode og lader videre med det sidste setpoint,
  til det er fuldt. Sonnen har ingen nedtælling som Huawei og Growatt. Sæt batteriet i selvforbrug i dets app, hvis HA er nede længe.
- **Reserve under batteriets egen buffer:** Wattlas' reserve kan sættes ned til 5 %, men Sonnens egen backup-buffer (`EM_USOC`)
  vinder – står den højere, holder batteriet selv igen dér. Sæt den lige så lavt i batteriets eget dashboard, hvis kapaciteten
  skal bruges (fundet af hornbech i drift).
- **Dagstællere og totaler** findes ikke i API'et og laves af Wattlas selv ud fra effekten (egne tællere).
- **Intet salg fra batteriet (1.1.5: bevidst ikke bygget).** API'et har et afladnings-setpoint (`POST /api/v2/setpoint/discharge/{W}` i
  manual mode), men om det sender strøm ud på nettet eller kun dækker huset, er ikke dokumenteret eller målt, og Sonnen har **ingen
  nedtælling**: dør Home Assistant midt i et salg, aflader batteriet videre til sin egen buffer. Setpointet kan heller ikke læses tilbage.
  Det bygges først, når en bruger har målt eksport og stop på et rigtigt batteri.
- Læsningen er bygget mod en rigtig SonnenBatterie (fw 1.40.5); styringen er ikke kørt i drift. Kør et døgn i skygge først.

## Lav din egen

1. Målingerne og styrekanalen er en del af integrationen (`kanaldata.py`, `maalekilde.py`, `styrekanal.py`): en ny inverter kræver en
   kanal dér (målingernes navne og fortegn – net positiv = køb, batteri positiv = afladning – og de skrive-entiteter, der skal have en værdi).
   Bed om det som et ønske på GitHub med inverterens entiteter.
2. Test først med styringen **slået fra**. Tjek i Udviklerværktøjer → Tilstande, at alle Wattlas-entiteter har værdier,
   og at fortegnene er rigtige.
