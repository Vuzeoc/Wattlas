# Sådan bruger du Wattlas

Wattlas kører af sig selv, når det er sat op: EMHASS lægger en ny plan hvert 5. minut, og Wattlas følger den hvert
30. sekund. Det meste af tiden skal du intet gøre. Denne side forklarer, hvad du kan skrue på, og hvornår det giver mening.

Rækkefølgen, Wattlas følger: **manuel tilsidesættelse → første aktive regel → planen**. Sikkerhedsgrænserne (sikringer,
faser, spænding, batteriets strømme og reserve) gælder altid, uanset hvad du vælger.

**Indhold:** [De første dage](#de-første-dage) · [Hverdagen](#hverdagen) · [Styring](#wattlas-styring--styring) ·
[Regler](#wattlas-styring--regler) · [Overvågning](#wattlas-styring--overvågning) · [Anlægstjek](#wattlas-styring--anlægstjek) · [Teknik](#wattlas-styring--teknik) ·
[Appen](#wattlas-appen) · [Planens logik](#wattlas--planens-logik) ·
[Når noget går galt](#når-noget-går-galt) · [Én eller flere invertere](#én-eller-flere-invertere) · [Elbil-lader](ELBIL.md)

## De første dage

1. **Se planen an, før den styrer.** Når indstillingerne er sat, laver EMHASS planer, og appen virker, men inverteren
   røres først, når du slår **Wattlas styrer batteriet** til. Kig på *Planens logik* et døgn eller to: giver
   beslutningerne mening, og består de 7 tjek?
   Vil du se, præcis hvad Wattlas ville sende til inverteren, så slå **Skygge (vis kun)** til sammen med styringen (se nedenfor).
   De første 3 dage kender Wattlas ikke husets forbrugsmønster endnu og regner med forbruget lige nu (eller de dage,
   der er gået). Derefter bruger den gennemsnittet af den sidste uge, justeret efter udetemperaturen.
2. **Slå styringen til, mens du er hjemme.** Hold øje med *Overvågning* og med inverterens egen app den første dag.
   Ser noget forkert ud, så slå styringen fra – inverteren går tilbage til selvforbrug.
3. **Sæt beskeder op.** Skriv din telefon (fx `notify.mobile_app_din_telefon`) i *Send også beskeder til*, og tryk *Send testbesked* i *Overvågning*.
4. **Tjek økonomien efter en uge.** *Økonomi* viser, hvad Wattlas har sparet i forhold til ikke at have batteri.

## Hverdagen

Normalt skal du ingenting. Det, folk typisk bruger:

| Situation | Gør dette |
|---|---|
| Storm eller varslet strømsvigt | slå **Stormvarsel** til (se nedenfor) – eller **Lad nu** til 100 % og hæv **Reserve** et par dage |
| Ferie | slå **Ferie** til og skriv, hvornår I tager af sted og kommer hjem (se nedenfor) |
| Gæster eller et dyrt apparat skal køre i aften | **Gem batteriet** nogle timer i forvejen, eller en regel |
| Strømmen er dyr nu, men planen venter | **Brug batteriet** |
| Vinter (lidt sol, kolde nætter) | hæv **Reserve** til 20–30 % |
| Netselskabet skifter tarif (sommer/vinter) | Indstillinger → Enheder og tjenester → Wattlas → **Konfigurer** → *Netselskab* (følger selv med) eller *Priser* |
| Forkert tal i opsætningen (fx fasegrænse, strømme i A) | samme sted: **Konfigurer** → *Batteri* eller *Elnet* – ændringen bruges med det samme |
| Arbejde på inverter eller batteri | slå **Wattlas styrer batteriet** fra først |
| Ny version af Wattlas | opdatér *Wattlas* i Markedspladsen, vent til reparationen *Genstart for at fuldføre Wattlas* kommer (under et minut), og tryk *Genstart*; dine indstillinger bevares. Genstarter du med det samme, beder Wattlas om én genstart mere. Fra en version med YAML-pakker (før 1.0.0) kræver det altid to genstarter |

## Wattlas Styring → Styring

### Øverst: hvad sker der nu
Den store linje fortæller, hvad batteriet gør lige nu (lader fra sol eller net, forsyner huset eller hviler), og om planen
er frisk. *Planens logik ›* (på Wattlas, lige efter Live) forklarer hvorfor.

**Hvorfor køber huset strøm, når batteriet ikke er tomt?** Det er bevidst. Rækker batteriet ikke til alle de dyre timer,
lader planen det kun dække en del af huset (afladningen holdes under en grænse i watt), og resten købes fra nettet, mens
prisen er lavere. Batteriet gemmes så til de dyreste timer. Det ses i *Planens logik* som en halv time, hvor både batteri
og net forsyner huset.

### Manuel tilsidesættelse
Til de gange, hvor du ved noget, planen ikke ved. Vælg først **varighed** (30 min, 1, 2 eller 4 timer eller til midnat),
og tryk så **Start** på en af knapperne. Tryk **Stop** for at afbryde. En tilsidesættelse udløber altid af sig selv.

| Knap | Hvad den gør | Brug den når |
|---|---|---|
| **Lad nu** | køber strøm og lader til det valgte niveau (60, 80 eller 100 %) | der er varslet storm eller strømsvigt |
| **Ingen netopladning** | batteriet må kun lades af solen | du ikke vil købe strøm til batteriet, fx fordi du venter sol |
| **Gem batteriet** | batteriet aflader ikke; huset bruger nettet | du vil gemme strømmen til senere, fx en dyr aften |
| **Brug batteriet** | batteriet forsyner huset ned til reserven | strømmen er dyr nu, og planen vil vente |
| **Stop solsalg** | overskudssol sælges ikke | salgsprisen er lav, eller du vil holde eksporten nede. *Automatisk igen* slår det fra |
| **Sælg batteriet** (1.1.2, eksperimentel) | sælger fra batteriet ned til 50 %, 30 % eller reserven (dog aldrig under 20 %) – kun ved positiv salgspris, med højst afladegrænsen. Kan der ikke sælges (fx salgspris ≤ 0), forsyner batteriet huset ned til målet, og planens netopladning springes over imens; står batteriet under målet, holdes det | salgsprisen er høj nu. Vises kun med *Må sælge fra batteriet* slået til og en inverter, der kan |

*Seneste tilsidesættelser* viser de sidste 7 dage.

### Indstillinger til optimeringen
Disse tal sendes med til EMHASS ved hver beregning. Planen tager altså højde for dem i stedet for at kæmpe imod dem.

| Indstilling | Betydning | Tommelfingerregel |
|---|---|---|
| **Højeste batteriniveau** | så højt lader planen fra nettet. Solen kan stadig fylde batteriet, og den ugentlige fuldladning går til 100 % | 100 % |
| **Reserve** | laveste batteriniveau i planen | 15–20 % til daglig; hæv den om vinteren eller ved stormvarsel. Kan sættes ned til 5 %: hvor lavt dit batteri må gå, ved din installatør eller batteriets datablad – lavere giver mere slid |
| **Batteri ved planens slutning** | hvor meget der skal være tilbage, når planens horisont slutter | 20–30 %, så planen ikke tømmer batteriet lige før en dyr morgen |
| **Maks. køb fra elnettet** | højeste import, planen må bruge – samme tal som *planens importgrænse* i opsætningen (`number.wattlas_maks_netimport_w`, W; vist i kW og A pr. fase). Fra 1.1.5 er det én grænse | under importloftet fra opsætningen (som reguleringen altid holder) |
| **Batterislid** | hvad en afladet kWh koster i slid | batteriets pris / (kapacitet × cykler). Højere = færre små runder |
| **Skånsom ladning** (avanceret, 1.1.5) | netladningen fordeles med højst denne effekt (W), i stedet for fuld kraft i den billigste halve time – men kun når planen med den lavere effekt aldrig har mindre i batteriet, før det aflader eller sælger, når samme højeste og slut-niveau (± 0,5 %) og højst koster 1 kr. mere over planen. Ellers bruges planen med fuld kraft. Solen lader som før (reguleringen styrer kun netladningens effekt), og alle grænser gælder uændret | fx en tredjedel af din ladeeffekt. **0 = fra** (standard). Valget og den ekstra beregningstid står i `sensor.emhass_gemt_plan`, egenskaben `skaansom` (*brugt*, *hård: grund* eller *ikke nødvendig*) |
| **Ugentlig fuldladning** | lader til 100 % mindst én gang om ugen | lad den være slået til; LiFePO4-celler skal balanceres |
| **Må sælge fra batteriet** (eksperimentel, avanceret) | planen må sælge fra batteriet, når det betaler sig, og Wattlas sætter så inverteren i *Export First* | Deye via Solarman, ESPHome eller SunMate (på ESPHome *Selling first*, på SunMate tallet 0), Growatt, Growatt SPH, SolaX, Sofar, Solis og Huawei (1.1.5) – ikke Deye parallel, SPF og Sonnen; slået fra som standard. Prøv først i Hvad-hvis. Se nedenfor |
| **Sælg solen først, når prisen er høj** (eksperimentel, avanceret, 1.1.17) | er salgsprisen mindst 10 øre højere nu, end når solen ellers fylder batteriet senere samme dag, sælges solen, og batteriet venter – kun når prognosen giver mindst halvanden gang den sol, batteriet mangler | Growatt (GEN4/VPP), SolaX og Solis, som selv går tilbage til normal drift, hvis Home Assistant går ned – og Deye via Solarman, hvor batteriets ladestrøm sænkes til 10 A imens (dør Home Assistant, lader batteriet langsomt, til den kører igen – se [SIKKERHED.md](SIKKERHED.md)). Standard fra, ikke prøvet på en rigtig inverter. Lader eller aflader batteriet alligevel, eller falder solen, får batteriet solen resten af halvtimen; tre gange i træk, og det holder fri i et døgn (slå indstillingen fra og til for at starte forfra). Nær din højeste eksport får batteriet også solen resten af halvtimen, så med et lavt eksportloft og meget sol sker det sjældent. Varmt vand startes ikke af soloverskud imens. Kommer solen ikke, er batteriet mindre fyldt om aftenen |
| **Wattlas styrer batteriet** | hovedafbryderen | slå fra = inverteren kører selvforbrug med din reserve |
| **Skygge (vis kun)** | Wattlas planlægger og regulerer som normalt, men skriver intet til inverteren | til et nyt anlæg, en eksperimentel styrekanal eller ved siden af den styring, du bruger i dag. Slå både styringen og skyggen til |

**Batteriets ladekurve (1.1.5, automatisk):** de fleste batterier (BMS) skruer selv ladestrømmen ned, når de er næsten fulde – nogle også langt
før. Wattlas lærer det af sine egne målinger under netladning i hele SOC-området (fra 1.1.6) – kun når batteriet tog tydeligt mindre, end Wattlas bad om (mindst 15 A og 15 % mindre) – og
planen regner så med den lavere ladeeffekt: den lader tidligere eller længere, når den billige tid er kort. Kurven gælder også *fuld kl.* og den
ugentlige fuldladnings start. Lader batteriet slet ikke, tæller det ikke som en måling (1.1.10). Et bånd regnes mindst så højt som det højeste bånd over det (1.1.10). Indtil der er nok målinger (10 pr. SOC-bånd; 6 før 1.1.10. Båndene er hver 10 % op til 80 %, derefter 85, 90, 95 og 98 %), og når målingerne er mere end 14 dage gamle, regner
planen som før med fuld ladeeffekt helt op. Kurven gør aldrig en grænse højere, og reguleringen er uændret. Den kurve, planen brugte, står i
`sensor.emhass_gemt_plan`, egenskaben `ladekurve` (SOC og brøkdel af ladeeffekten for en halv time fra den SOC). Kræver EMHASS 0.20 eller den
lette hjerne; en ældre EMHASS regner planen igen uden kurven

**Skygge:** øverst på siden står så *Wattlas i skygge* og fx *Ville lade fra nettet med ca. 40 A*. Den fulde liste over,
hvad Wattlas ville have skrevet (ladestrøm, mål-SOC og effekt pr. tidsprogram, netladning og solsalg), står i
`sensor.wattlas_skygge` (egenskaben `ville`). Slår du skyggen til, mens Wattlas styrer, sættes inverteren først tilbage til
selvforbrug; slår du den fra, overtager Wattlas på den normale måde. I skygge holdes en *fleksibel forbruger*, som Wattlas
styrer, slukket – slå *Wattlas styrer forbrugeren* fra imens, hvis den skal køre som før. Økonomien måler, hvad batteriet faktisk har sparet, også i skygge (altså med
den anden styring).

Er du i tvivl om en ændring, så prøv den i **Hvad-hvis** først.

### Hvad-hvis
Prøv andre indstillinger uden at røre den rigtige styring.

1. Skru på reserve, slut-niveau, maks. køb og slid. Slå evt. **Med fleksibel forbruger** eller **Må sælge fra batteriet** til.
2. Tryk **Beregn**. EMHASS laver en ekstra plan ved siden af den rigtige.
3. Sammenlign: regning for hele horisonten, køb fra nettet, solgt til nettet, batteri afladet, laveste batteriniveau og strøm
   tilbage ved slut, plus en graf over
   batteriniveauet med og uden ændringen.
4. Er du tilfreds, tryk **Brug disse indstillinger**. Så kopieres tallene over i den rigtige styring.

Et plus i *Forskel* betyder, at ændringen koster penge. Det kan være fint, hvis du får det, du bad om, fx mere reserve.
*Forskel* regner også strømmen, der er tilbage, når planen slutter, som værd planens billigste købspris efter tab og slid – ellers
ville en plan, der tømmer batteriet, se billigere ud, end den er. Derfor er *Forskel* ikke altid *Hvad-hvis* minus *Nuværende plan*.

**Må sælge fra batteriet:** regner ud, om det ville betale sig at sælge strøm fra batteriet til nettet med dit batteri (eller et
andet) og de næste timers priser. Det er kun en beregning – styringen sælger kun fra batteriet, når du har slået *Må sælge fra
batteriet* til. Det betaler sig typisk kun, når batteriet har mere, end huset bruger, før det fyldes igen (stort batteri, lille forbrug,
høj salgspris).

### Salg fra batteriet (eksperimentel: Deye via Solarman, ESPHome eller SunMate – fra 1.1.3 også Growatt og Growatt SPH, fra 1.1.5 SolaX, Sofar, Solis og Huawei)
Slår du **Må sælge fra batteriet** til, må planen sælge strøm fra batteriet til nettet, når salgsprisen efter tab og slid er mere værd end
strømmen senere i huset. I de halve timer, planen sælger, sætter Wattlas inverterens arbejdstilstand (*Work mode*) til **Export First**:
det aktive tidsprogram får planens mål (mindst din reserve) og effekt, og de fem andre programmer får 0 W. Bagefter sættes din egen
arbejdstilstand tilbage – den huskes, før Wattlas skriver første gang. Øverst på Styring står *Sælger fra batteriet til elnettet*, og
`switch.wattlas_batterisalg_aktiv` er tændt, til salget er bekræftet stoppet.

- **Kun når alt passer:** frisk plan og målinger, positiv salgspris, solsalget ikke stoppet, ingen tilsidesættelse eller regel (undtagen *Sælg batteriet*), storm, elbil-hold
  eller fuldladning, batteriet over planens mål og reserven, under eksportloftet (solen regnes med) og fasegrænsen, ingen import, og huset
  bruger ikke selv planens afladning (1.1.3). Holder *maks. eksport* effekten så lavt, at den ikke kan dække både huset og 600 W salg, startes
  salget ikke (1.1.11). Ellers stoppes salget straks. **Ved fasegrænsen og eksportloftet skrues salget ned i stedet for
  at stoppe (1.1.3)** og holdes nede resten af halvtimen; det stopper kun, hvis det ikke hjælper inden for 20 s, hvis effekten allerede står
  på 600 W, eller hvis en fase når hovedsikringen – så prøves der først igen næste halve time.
- **Effekten (1.1.3):** Deye bruger programmets effekt i Export First som loft for batteriets afladning (målt) – eksporten er effekten minus
  husets forbrug. Salget starter derfor på planens eksport (ud over solen) plus husets målte forbrug (højst planens afladning, din afladeeffekt og eksportloftet
  minus solen), og effekten rettes efter den målte eksport allerede i næste runde. Eksportloftet regnes aldrig højere end inverterens eget
  salgsloft (Deye via Solarman: *Max Sell Power*), og er inverterens salgsloft over hovedsikringen, får du en reparation – sæt det ned i
  inverterens app (Wattlas ændrer det ikke).
- **Bekræftet på målt effekt:** der sælges kun mindst 600 W. Sælger batteriet ikke inden for 1½–2 minutter, sættes din tilstand tilbage, de andre
  programmer får selvforbrugets værdier igen, du får en reparation, og der prøves igen i næste halvtime – efter tre mislykkede forsøg i træk
  først i næste programperiode (eller når du slår indstillingen fra og til). Er stoppet ikke målt inden for to minutter, sættes alle
  programmer til 0 W, du får en reparation og en besked, og Wattlas prøver igen efter 5 og derefter hvert 15. minut.
- **Ikke soloverskud:** mens der sælges, tæller eksporten ikke som sol for varmtvandet og elbilens solladning.
- **Din egen Export First:** Wattlas husker din tilstand, fra et salg begynder, til det bevisligt er givet tilbage (din tilstand læst
  tilbage, salget målt stoppet og programmerne normale) – kun i det vindue regnes Export First som Wattlas' eget salg. Ellers er Export
  First din egen (eller en anden styrings): Wattlas rører ikke tilstanden – heller ikke i skygge eller med indstillingen fra – men skriver
  heller ikke sine normale programværdier (de ville sælge batteriet ud): når den skifter til Export First, får alle seks programmer 0 W
  inden for få sekunder (mens Wattlas styrer og har overtaget inverteren; i skygge skrives intet), og du får reparationen *Inverteren står i
  Export First*. Indtil da sælger inverteren med de værdier, programmerne har. Brug derfor ikke Export First selv sammen med Wattlas' styring.
- **Restrisiko:** dør Home Assistant midt i et salg, kan ingen sætte tilstanden tilbage, og inverteren sælger videre. Efter alt at dømme
  stopper den ved programmets SOC, men det er **ikke målt** – i værste fald fortsætter den ned til inverterens egen bundgrænse
  (Deye: *Battery → Low Batt*). **Sæt Low Batt i inverteren til det laveste, du kan acceptere, før du slår salg fra batteriet til.**
  Kører Home Assistant, men Wattlas kan ikke indlæses, sætter nødstoppet din tilstand tilbage inden for et par minutter. Se [SIKKERHED.md](SIKKERHED.md).
- **Growatt og Growatt SPH (1.1.3, ikke prøvet på rigtige invertere):** inverterne har ingen arbejdstilstand. Wattlas' eget valg
  (`select.wattlas_growatt_salg` / `select.wattlas_sph_salg`, "Normal"/"Sælg") er tilstanden, og kanalens styring oversætter det: negativ
  *VPP Power* (Growatt) eller *Grid First Time 1* med planens mål som stop-SOC (SPH). Skift ikke valget selv. Se [STYREKANALER.md](STYREKANALER.md).
- **SolaX, Sofar, Solis og Huawei (1.1.5, ikke prøvet på rigtige invertere):** som Growatt – Wattlas' eget valg (`select.wattlas_<kanal>_salg`;
  Huawei med og uden EMMA: `select.wattlas_huawei_salg`), som kanalen oversætter til *Enabled Battery Control* (SolaX), Passive Mode med
  batteriet låst på effekten (Sofar), *Battery Charge* med negativ effekt (Solis) eller en tvungen afladning (Huawei). Alle har en nedtælling
  i inverteren: dør Home Assistant, stopper salget selv (SolaX efter ca. 20 s – Wattlas sætter *Remotecontrol Duration* til 20 s under salg,
  Solis 5 min, Sofar og Huawei 10 min). Ikke Deye parallel, SPF
  (off-grid) og Sonnen (ingen nedtælling) – se [STYREKANALER.md](STYREKANALER.md).
- **Deye via ESPHome (klatremis, 1.1.1):** det samme, men gennem ESPHome-valget *Limit control mode* (`select.<prefix>_limit_control_mode`):
  **Selling first** i stedet for Export First, og din egen tilstand er typisk *Zero export to CT*. Det er det samme Deye-register (142) som
  Solarmans *Work mode*, men **ESPHome-vejen er ikke prøvet på en rigtig inverter** – kun i test og i en simuleret ESPHome-Deye. ESPHome viser
  først et nyt valg, når registrene læses igen (klatremis: hvert 15. sekund), så Wattlas venter op til 45 s på det. Hvert salg og stop
  bekræftes på den målte effekt, ellers sættes din tilstand tilbage, og du får en reparation. Indstillingen vises kun, når valget findes med
  *Selling first*. Sæt *Low Batt* først, følg det de første dage, og meld gerne tilbage.
- **SunMate Pulse (1.1.1):** SunMate Pulse har ingen valgliste, men tallet *workmode* (`number.<prefix>_workmode`); Wattlas antager, at det er Deyes register 142 som tal: **0 = Selling first** (salg), 1 = Zero export to load, **2 = Zero export to CT** (standard). Tallene er **antaget, ikke målt**. Wattlas skriver 0 i de halve timer, planen sælger, og ellers dit eget tal (husket før
  første skrivning). Hvert salg bekræftes på den målte eksport – er tallene forkerte, viser målingen intet salg, din tilstand sættes tilbage,
  og du får en reparation. Wattlas rører ikke SunMates *max sell power* (`number.<prefix>_max_sell_power`): står den lavt eller på 0,
  begrænser eller stopper den salget. Indstillingen vises kun, når tallet findes, og 0 ligger mellem dets min og max.

**Et andet batteri:** skriv en anden størrelse under *Batteri* (0 = intet batteri). Strømmen i batteriet nu og reserven
regnes i kWh, så et større batteri ikke får gratis strøm. Batteriet vises så i kWh, og *Forskel pr. døgn* er med. Det er
regnet på de næste timers priser og sol: et døgn i november siger ikke meget om sommeren, og batteriets pris er ikke med.
*Brug disse indstillinger* rører aldrig batteristørrelsen.

### Varmt vand på billig strøm
Har du en varmtvandsbeholder i Home Assistant (`water_heater.…`, eller en `number.…` med beholderens mål), kan Wattlas hæve
målet i den billigste tredjedel af døgnets timer, og når solen sender over 1,5 kW ud på nettet. Varmt vand er et billigt batteri.

- **Ekstra grader** (standard 10 °C). Aldrig over beholderens eget maksimum eller 75 °C. Et hævet mål holdes mindst 30 minutter,
  så beholderen ikke tændes og slukkes hvert 5. minut, når den selv æder soloverskuddet.
- Kun når Wattlas styrer batteriet (ikke i skyggedrift eller med hovedafbryderen slået fra).
- Bagefter sættes **dit eget mål tilbage**: når timen ikke længere er billig, når du slår det fra, når målingerne er gamle,
  når importloftet er nået, efter en genstart og når Wattlas fjernes. Er beholderen offline, sker det, når den er tilbage
  (fjernes Wattlas imens, får du en besked om at sætte den selv).
- Ændrer du selv målet, mens det er hævet, er det dit nye ønske, og Wattlas sætter ikke noget tilbage.
- Slået fra som standard. Beholder-feltet er låst, mens målet er hævet.
- **Soloverskud** har to valg (standard: som før): *kun med fuldt batteri* (husbatteriet er ladet helt op – eller nået planens
  højeste niveau, hvis du har sat det lavere) og *i mindst N minutter* uafbrudt over grænsen, så et kort salg ikke starter beholderen.
  Falder overskuddet under grænsen et øjeblik, eller er målingen ukendt, starter tiden forfra – også efter en genstart.
- **Boost-valg** med usynlige tegn (fx myUplinks "One-time increase", der har en blød bindestreg): Wattlas sender det valg, der står i
  beholderens egen liste. En valgliste kan også være en komfort-tilstand (fx Normal → Luxury). Melder den "unknown" (myUplink, når
  forbindelsen kommer tilbage), sætter Wattlas den alligevel tilbage, når den ikke skal varme længere – starte gør den kun på en læsbar tilstand.
- Er der stoppet, fordi en fase eller importloftet var fyldt, hæves der først igen efter en halv time.

**Boost** (fx varmepumper uden et mål, Wattlas kan hæve): vælg i stedet en kontakt (`switch`/`input_boolean`), en valgliste
(`select`/`input_select`, fx *Hot water boost* med valget *engangsopvarmning*) eller en knap (`button`). I de samme timer tænder
Wattlas kontakten, vælger dit **boost-valg** eller trykker på knappen.
- Kontakten slukkes og valglisten sættes tilbage til det, den stod på, når timen ikke længere er billig (tidligst efter 30 min) –
  men valglisten kun, hvis den stadig står på Wattlas' valg. En knap og en engangsopvarmning, der selv går tilbage, er én opvarmning.
- Står den allerede på boost (fx din egen), starter Wattlas den ikke. Højst én opvarmning pr. 3 timer; en kontakt, Wattlas selv
  har slukket, kan tændes igen efter 10 minutter. En kontakt slukkes altid ved stop.
- Wattlas ved ikke, hvad pumpen gør under boosten (fx om en elpatron hjælper til). Har du allerede en automation, der starter
  den samme boost, så brug kun én af dem.

### Fleksible forbrugere (op til tre)
Lad planen vælge de bedste timer til et apparat, der bare skal køre et vist antal timer pr. døgn: varmtvandsbeholder,
pool eller affugter. Forbruger 2 vises, når forbruger 1 har en kontakt, og forbruger 3, når forbruger 2 har.

| Felt | Betydning |
|---|---|
| **Navn** | det, appen kalder den |
| **Kontakt** | den entitet, Wattlas tænder og slukker: `switch.…`, `light.…` eller `input_boolean.…` |
| **Effekt** | hvad apparatet bruger, når det kører (W) |
| **Faser** | 1 eller 3. Er du i tvivl, så 1 – så holdes der mest plads |
| **Timer pr. døgn** | hvor mange timer det skal køre i hver periode |
| **Skal være færdig kl.** | periodens slut; en ny periode starter her |
| **Wattlas styrer forbrugeren** | slår styringen til. Kan først slås til, når kontakten findes |

Wattlas tænder kun kontakten, når planen er frisk og har lagt en kørsel i dette tidsrum, og slukker den, når timerne er
brugt. Beder du om flere timer, end der er tilbage inden fristen, planlægges så mange, der kan nås. Uden plan er kontakten
slukket, så sørg for, at apparatet har sin egen termostat eller sikring.

**Fasevagten:** kontakten tændes kun, når der er plads på alle tre faser (regnet på den værste) og under importloftet. Fylder
batteriets netladning, viger den først. Er hovedsikringen alligevel overskredet i et minut, eller fasegrænsen eller importloftet i 10
minutter, slukkes forbrugeren, og der går mindst 10 minutter, før den tændes igen. (Er hovedsikringen ikke sat, er det 1 minut over fasegrænsen eller loftet.) Det er et værn oven på apparatets egen sikring, ikke i stedet for den: Wattlas ser
målingerne hvert 30. sekund, og går Home Assistant ned, bliver kontakten stående.

**Flere forbrugere – nummeret er prioriteten.** Planen lægger dem alle sammen med batteriet. Fasevagten er fælles: en forbruger,
der lige er tændt, regnes med, til målingerne viser den, og de tændes på skift (højst én ad gangen). Venter forbruger 1 på plads,
starter 2 og 3 ikke imens. Er der for lidt plads, slukkes det højeste nummer først (har en lavere ikke slukket efter 10 minutter, slukkes de højere alligevel);
over hovedsikringen – eller fasegrænsen, hvis hovedsikringen ikke er sat – slukkes alle efter 1 minut.
Kan planen ikke regnes med dem, regnes den først uden forbrugerne og derefter også uden elbilen – appen viser *ok (uden forbruger)*.

**Elbil-laderen er ikke en fleksibel forbruger.** Den styres for sig (fanen Elbil) og har sin egen fasevagt. I *Auto* er bilen
allerede med i planen sammen med batteriet og forbrugerne, så den skal ikke også sættes op her.

**Elbilen må ikke tømme husbatteriet:** vælg laderens effekt (W eller kW) under Indstillinger → Enheder og tjenester → Wattlas → Konfigurer →
*Elbil-lader*. Mens bilen lader (over 500 W, og husets måling viser mindst halvdelen), lader batteriet ikke bilen; det må gerne lades. *Brug
batteriet* – manuelt eller som regel – vinder. Husprognosen trækker bilens forbrug fra.
- På Deye og Huawei dækker batteriet stadig husets eget forbrug, hvis planen vil bruge det, og kun bilens strøm købes. På de andre invertere aflader batteriet ikke, mens holdet er på, og hele huset køber fra nettet, også i dyre timer.
- Det virker kun, mens Wattlas styrer. Har den ingen plan, eller er laderens måling væk, styres der som ellers.
- SonnenBatterie kan ikke holdes. Growatt SPF skriver højst hvert 10. minut og 40 gange i døgnet, så holdet kommer senere dér.
- Hænger laderens sensor på et lavt tal (fx 3,7 kW), mens huset bruger meget, kan holdet blive stående. Se banneret i appen.

**Lader til elbil (tænd/sluk):** vælg laderens kontakt, skriv ladeeffekten (fx 11000 W, 3 faser) og timerne (kWh ÷ kW). Laderen skal
have sin egen maks. strøm og offline-grænse, sat af installatøren, og der må ikke være anden belastningsstyring på den. Wattlas
regulerer ikke ladestrømmen, kender ikke bilens batteri og er ikke prøvet på en rigtig lader.

Prøv den i Hvad-hvis først, så du kan se, hvornår den vil køre.

### Enkel eller avanceret
Appen viser som standard kun det, de fleste bruger. Slå **Avanceret** til nederst i *Indstillinger til optimeringen* for at se regler, hvad-hvis,
fleksibel forbruger, ferie og storm, batterislid og elbilens ekstra grænser. Det er kun visningen: det, der er slået til, vises og virker altid.

### Ferie og storm
Kortet ligger nederst på *Styring*. Alt er slået fra, indtil du slår det til – så er planen præcis som før.

| | Hvad sker der |
|---|---|
| **Ferie** | Skriv *Fra* og *Hjem igen*. I perioden regner planen kun med det, huset bruger af sig selv (køleskab, standby, varmepumpe: den laveste halve time fra de sidste dage), så den ikke køber strøm til en tom bolig. Fra hjemkomsten regnes der normalt igen, så batteriet er klar, når I kommer hjem. Bagefter tælles ferie-dagene ikke med i forbrugshistorikken (kun når der er mindst 3 andre dage tilbage) |
| **Når alle er væk et døgn** | Det samme, uden datoer: når alle personer i Home Assistant har været væk i 24 timer, og til den første kommer hjem. Kræver, at personerne har en tracker, der virker |
| **Stormvarsel** | Ved et orange eller rødt varsel om storm eller torden fra **Meteoalarm** (dækker DMI – integrationen sættes op for sig), eller vindstød over 25 m/s i vejrudsigten inden for 36 timer, fylder planen batteriet i de billigste timer og tømmer det ikke under 80 %. Kan de billige timer ikke nå det, før stormen begynder, lades der fra nettet i god tid (inden for importloftet), også selv om en tidsstyret regel siger andet, og en tidsstyret *brug batteriet* springes over. Under 80 % aflader batteriet ikke. *Højeste batteriniveau* gælder også under storm. En fundet storm holdes til sit eget slut (varslets udløb, højst 3 døgn), også hvis vindstødene dykker eller vejret ikke svarer et øjeblik. **Falder nettet ud** (ingen spænding på faserne), holder stormen ikke batteriet tilbage – så forsyner det huset |
| **Forsigtig solprognose** | Kun med Solcast: regn med mindre sol, når Solcast er usikker. 0 % = Solcasts eget bud, 100 % = Solcasts forsigtige bud (10 %-prognosen) |

**Meteoalarm** sættes op i `configuration.yaml` (integrationen har intet opsætningsvindue):

```yaml
binary_sensor:
  - platform: meteoalarm
    country: denmark
    province: "DIT OMRÅDE"          # skriv området, præcis som det står på meteoalarm.org
    language: da-DK                 # skal findes i varslet, ellers fejler integrationen
```

Home Assistants Meteoalarm viser kun det første varsel for området. Står et gult regnvarsel foran et orange stormvarsel, ser Wattlas ikke stormen
der – vindstødene i vejrudsigten fanger den så tit alligevel.

Godt at vide om stormen: kan planen ikke regnes med stormen (fx for lidt plads under importloftet), regnes den med "hold niveauet" og ellers uden storm,
og du får en besked – reguleringen lader stadig op til 80 % før stormen. En manuel tilsidesættelse vinder altid. Går Wattlas selv i selvforbrug
(nødvejen, når noget er galt), holder inverteren din reserve (under stormvarsel mindst 80 %).

Til egne automationer: `binary_sensor.wattlas_ferie`, `binary_sensor.wattlas_storm`, `sensor.wattlas_prisniveau` (billig, normal eller dyr – samme
tredjedele som prisstriben) og `binary_sensor.wattlas_problem` (tændt, når en alarm under *Overvågning* er tændt – i skygge tæller *Styrekanal til inverteren* ikke).

## Wattlas Styring → Regler
Faste regler for bestemte tidsrum, fx "hverdage 16–21: gem batteriet".

1. Tryk **+ Ny regel**, giv den et navn, og vælg type, dage og tidsrum.
2. Slå den til med kontakten til venstre.
3. Tryk **Gem regler**. Intet ændres, før du har gemt. Har en anden enhed gemt regler, siden du begyndte, afvises gemningen med en
   besked (tryk *Fortryd*, og lav ændringen igen) – ellers kunne den anden enheds regler forsvinde.

Typerne er de samme som de manuelle tilsidesættelser, plus **Lad fra elnettet til …** med et valgfrit niveau. **Sælg batteriet ned til …**
(1.1.2) findes kun med *Må sælge fra batteriet* slået til; slås indstillingen fra, gælder sådan en regel ikke (den næste aktive regel gælder).
Står batteriet under reglens mål, gælder den næste regel i samme tidsrum; findes der ingen, holder reglen batteriet (intet salg, ingen
opladning fra nettet), til dens tidsrum slutter. Målet er 20–100 % (et tomt felt bliver 80 %); en sælg-regel med et mål uden for det gælder
ikke. Stormvarslet går forud for en regel.
Dagene kan være alle, hverdage (arbejdsdage), fridage/helligdage eller weekend; hverdage og fridage kommer fra Workday,
så helligdage tæller med. Går tidsrummet hen over midnat (fx 22–06), afgøres dagen af klokkeslættet lige nu: tiden efter midnat hører
til den nye dag (en hverdagsregel stopper altså fredag ved midnat og gælder mandag fra kl. 00).

**Engangsregel (1.1.1):** **+ Engangsregel** laver en regel, der kun gælder fra en dato og tid til en anden (fx "lad fra elnettet til 80 %
i dag 18–20"). Den lægges øverst (den første aktive regel gælder), udløber af sig selv ved sluttiden og fjernes, næste gang reglerne
gemmes. Mangler eller er tidspunkterne ugyldige, gælder den aldrig. Tiderne er husets tid (som feriens), også når du åbner appen fra en
anden tidszone. Sikkerhedsgrænserne gælder stadig.

Reglerne ændrer kun det, styringen udfører. EMHASS kender dem ikke, så *Planens logik* kan vise noget andet i de tidsrum.
Brug hellere **Indstillinger til optimeringen**, hvis det, du vil, kan siges som et tal. Så regner planen med det.

## Wattlas Styring → Overvågning
- **Advarsler**: alt grønt = alt i orden. En gul linje fortæller, hvad der er galt (fx manglende plan, gamle målinger,
  høj netbelastning, batteritemperatur). Har du valgt en føler ved batteriet (*Konfigurer → Forbindelser*, valgfri), kommer
  *Koldt ved batteriet*, når den har vist under 5 °C i 30 minutter. Den advarer kun – Wattlas styrer ikke efter den.
  *Batteriet får for lidt strøm* regnes hver morgen kl. 08:15: har batteriet i nat fået under halvdelen af det, planen fra aftenen før sagde, eller nåede
  det et meget lavere niveau, end det plejer, og kom ned mod reserven, selv om elpriserne gjorde det værd at lade? Én dag med et lavt niveau er for det meste vejret, så den
  står kun under Anlægstjek. Sker det igen, kommer advarslen. Regnede planen med, at batteriet var nok til de dyre timer, var det lave niveau meningen, og så
  kommer den først efter fire dage i træk. Det normale er de sidste 14 dage, hvor det
  kunne betale sig at lade. Advarslen står, til batteriet er ladet normalt i to dage (dog ikke, mens du selv styrer). Den advarer kun, og den kræver mindst fire døgns historik eller en plan
  fra aftenen før.
- **Forbindelser og plan**: målekilde, styrekanal, planens alder og EMHASS-status.
- **Seneste beskeder**: Wattlas' beskeder de sidste 7 dage (fra logbogen; uden logbog kun den seneste), fx at styringen er stoppet, at
  EMHASS ikke kan genoptage, eller at salget fra batteriet ikke kan stoppes.
- **Beskeder til telefonen**: slå push og "normalt igen"-beskeder til eller fra. *Send testbesked* tjekker, at
  beskederne når frem (tjenesten `wattlas.besked`).
- **Beregn ny plan nu**: hvis du har ændret noget og ikke vil vente 5 minutter.
- **Test dit system** (eksperimentel, kun i avanceret): Wattlas beder batteriet lade fra elnettet i op til 4 minutter og
  derefter aflade til huset i op til 4 minutter. Det sker gennem den almindelige tilsidesættelse, så alle grænser gælder,
  og den udløber af sig selv. Svaret bygger på den målte batterieffekt. Bruger huset under 400 W, kan afladningen ikke
  vises, og svaret er *uafgjort*. Kræver, at Wattlas styrer (ikke skyggedrift), at batteriet står mellem 20 og 85 %,
  at ingen tilsidesættelse er i gang, og at elbilen ikke lader.
- **Andre automationer styrer også inverteren** (under Indstillinger → Reparationer): Wattlas ser hver time efter andre
  automationer og scripts, der rører de samme indstillinger i inverteren eller laderen. To styringer skriver oven i
  hinanden. Kun det, der står fast i automationen, kan ses, ikke navne, der bygges i en skabelon.

## Wattlas Styring → Anlægstjek
Wattlas regner hver morgen kl. 08.20 seks ting efter på den sidste uge, og når du trykker *Tjek nu*:
- **Opladning**: fik batteriet den strøm, det plejer? (det daglige selvtjek kl. 08.15, se Overvågning)
- **Målinger**: passer købt, solgt, sol, batteri og forbrug sammen, og passer det betalte med elprisen den dag? Ellers mangler der målinger
- **Tab i batteriet**: kommer der meget mindre ud, end der kommer ind?
- **Batteriet i de dyre timer**: er det tomt, fordi reserven er sat højt?
- **Salg af sol**: sælger du sol billigere, end du køber strøm?
- **Husets forbrug**: bruger huset meget mere end ugerne før?

Linjen øverst siger, om noget er i gang lige nu. Den ser både på de seks regnestykker og på historikken.

Hvert fund viser regnestykket og det, du selv kan gøre. *Ikke tjekket* betyder, at der ikke er målinger nok, eller at styringen har været slået fra. *Ikke aktuelt* betyder, at det ikke giver
mening på dit anlæg, fx at reserven allerede er lav.

### Hvad overvåges
Wattlas finder selv målingerne på din inverter. Kortet viser, hvad der bliver sammenlignet, hvad der mangler at blive lært, og hvad der ikke kan overvåges hos dig
og hvorfor. Reglerne bruges kun, når målingerne findes:

| Del | Det ser Wattlas efter |
|---|---|
| Solcellestrenge | Ingen strøm eller lav spænding, mens de andre har sol · mindre ydelse i forhold til de andre (pludseligt og langsomt) |
| Solcellerne i alt | Mindre, end prognosen plejer at ramme |
| Batteri | Mindre kapacitet (pludseligt og langsomt) · ét af flere batterier, der arbejder mindre end de andre · et niveau, der står stille |
| Elnet | Spænding uden for 207–253 V · en fase, der flytter sig i forhold til de andre |
| Inverter | Mere tab eller varme end normalt · inverterens egne fejltekster |
| Hus og varmepumpe | Højere forbrug i de roligste timer · en varmepumpe, der bruger mere ved samme udetemperatur |
| Elbil-lader (når Wattlas styrer den) | Langsommere ladning end normalt · stop, Wattlas ikke har bedt om |
| Målinger | En måling, der står stille, mens de andre ændrer sig |
| Styring | Batteriet følger planen dårligere end før |

- Det, der kan ses direkte, meldes med det samme. Resten kræver mindst 14 gode dage, og et langsomt fald mindst 30. Er der færre, står det højst som
  *Under observation*, og der sendes ingen besked
- Vender strengene forskelligt, følger forholdet mellem dem vejret og årstiden. Så kan en forskel i ydelsen ende som *Under observation* i stedet for en advarsel
- Varmepumpen og husets grundforbrug måles over 7 dage mod de ældste dage med samme udetemperatur. Har Wattlas ikke set 10 af dem endnu, fx i den første kulde, kan
  den ikke sammenligne
- Et batteri, hvis effekt står stille på 0 W, kan Wattlas ikke skelne fra et batteri, der holder pause
- Dage med en fejl kommer ikke med i det normale. Så længe en hændelse er i gang, sammenlignes der med tallene fra før den
- Begynder noget samtidig med en opdatering eller en ny grænse, er det kun en observation de første tre dage
- Under *Konfigurer → Overvågning* kan du vælge varmepumpens elmåler, tilføje en ekstra enhed eller fravælge en måling, du ved er forkert

Kun advarsler og driftsfejl giver en besked på telefonen. Bliver den samme ved, kommer der ikke en ny besked, medmindre den bliver alvorligere. Er den væk og kommer igen,
får du højst en ny besked hver 7. dag. En bekræftet driftsfejl, der kommer igen, siges efter et døgn.

### Historik
Her samles alt, Wattlas har meldt eller lagt mærke til. Tryk på en linje for at se, hvad der er målt, hvad der var forventet, hvornår det stod på, mulige årsager og
de beskeder, der er sendt.

Listen viser kun det, du ikke har læst. En hændelse er læst, når du har åbnet den, eller når du trykker *Markér alle som læst*. Læste hændelser ligger under
*Vis læste*, hvor der også står, hvor mange af dem der stadig er i gang. Bliver en læst hændelse mere alvorlig, eller kommer den igen, er den ulæst igen.

| Alvor | Betyder |
|---|---|
| *Information* | Noget, der er sket, eller som ikke kan regnes efter |
| *Under observation* | Det ser anderledes ud, men der er for lidt at gå ud fra |
| *Advarsel* | Målt eller regnet efter. Se på det |
| *Bekræftet driftsfejl* | Noget virker ikke, fx ingen kontakt til inverteren |

- **Ignorér**: du kender den. Der kommer ikke flere beskeder, medmindre den bliver klart værre
- **Markér som fejlagtig**: den passede ikke. Skriv gerne hvorfor. Dagene tæller med som normale igen
- **Det er med vilje**: du har selv ændret noget, fx fjernet et panel. Wattlas begynder at sammenligne forfra
- **Kendt årsag**: dit eget notat. Det bliver aldrig sendt til en AI

Aktive hændelser bliver i historikken, til årsagen er væk, også når de er læst. Overståede gemmes i 12 måneder, eller længere med *Gem overståede hændelser i*. At ignorere eller markere noget ændrer intet
i styringen, og sikkerhedsbeskeder bliver ved med at komme.


**Batterihistorik i 3D** viser batteriets niveau time for time de sidste 7, 14 eller 30 dage. Vælg mellem tre visninger af de samme tal:
- **3D-landskab**: alle dage som én flade. En dag, hvor batteriet ikke blev ladet op, ses som en dal. Fladen går præcis gennem hver times måling. Mellem målingerne
  er den kun trukket op, og den kommer aldrig over eller under de to målinger, den forbinder
- **Døgnkurver**: én kurve pr. dag
- **Varmekort**: ét felt pr. time. Virker også, hvor telefonen eller browseren ikke kan vise 3D

Tryk eller peg på en time for at se tallet, ændringen fra timen før og elprisen. På computer trækker du for at dreje, og efter et klik kan du zoome med hjulet. På
telefon trykker du først på grafen; tryk *Færdig* for at rulle på siden igen. Dage, hvor batteriet fik for lidt strøm, er orange. Timer uden måling er tomme, ikke 0 %.

Over grafen kan du vælge en anden måling: sol, husforbrug, elbil, fleksible forbrugere, elnet eller elpris. Elbil og forbrugere vises kun, hvis de er sat op.
Tallene kommer fra Home Assistants egne timetal, og grafen henter intet udefra.

### Spørg AI (valgfri)
**Den kan ikke ændre eller styre noget.** Vælg en AI under *Indstillinger → Enheder og tjenester → Wattlas → Konfigurer → AI*. Den skal være sat op i Home Assistant
først. Vejledning til Google Gemini: [GEMINI.md](GEMINI.md).

Sådan foregår det:
1. Wattlas sender timetal for målingerne på siden og sine egne navne for dem. *Vis det, der sendes* viser teksten
2. AI'en svarer ved at vælge fra lister: hvilken måling, hvornår på døgnet, siden hvilken dag, højere eller lavere, og en mulig årsag
3. Wattlas regner efter på lignende dage før. Holder det ikke, bliver det smidt væk. Det, der allerede er meldt, kommer ikke igen
4. Det, der holder, kommer i historikken. Det bliver kun til en advarsel, når Wattlas' egne tal viser det. AI'en kan ikke selv give en advarsel

Teksterne på siden er skrevet af Wattlas. AI'ens egne formuleringer bliver ikke vist.

- Under 14 dage med målinger giver intet svar
- Går et kald galt, prøver Wattlas ikke igen med det samme. Den venter længere for hver fejl i træk
- AI'en husker ikke noget fra gang til gang
- Den kan overse fejl og pege på noget, der ikke er en

### Forslag i ugerapporten
Har Wattlas regnet sig frem til noget, du selv kan gøre, står der ét forslag i ugerapporten søndag aften, højst hver 28. dag for det samme. Det er regnet af Wattlas,
ikke skrevet af en AI, og det kræver ingen AI. Slå det fra med *Forslag i ugerapporten* under Overvågning → Beskeder til telefonen.

Det hele står i `sensor.wattlas_anlaegstjek`. Intet i styringen læser den.

## Wattlas Styring → Teknik
Rå tal fra inverteren: strenge (PV) med spænding og strøm, udgang, net og husets last pr. fase, batteriets spænding,
temperatur og sundhed, inverterens egne indstillinger og de 6 tidsprogrammer, som Wattlas skriver løbende.
Kun til aflæsning. Inverterens indstillinger ændres i inverteren eller Solarman, ikke her.

## Wattlas → Planens logik
Fanen ligger på Wattlas lige efter Live (før 1.1.0: på Wattlas Styring). Viser, hvad EMHASS har planlagt for de næste 24–48 timer, og hvorfor:

- nøgletal for perioden: forventet regning, køb, sol, batteri og prisspænd
- **Pris og batteriniveau**: én søjle pr. halve time, farvet efter hvad batteriet gør. Højden er prisen, ikke mængden. Lader batteriet med under 1 kW, er søjlen svag
- **Energi pr. halvtime**: sol, net, batteri og salg
- **Elbilen** (kun når den er med i planen, i *Auto*): en stribe under søjlerne i den første graf, sin egen del af søjlen i den anden, og tidsrum, kWh og pris i forklaringen. Har bilen ingen afgangstid, står det også dér
- Hold musen over en af de to grafer, eller tryk og træk med fingeren, for at se halvtimens tal: tid, hvad batteriet gør, købs- og salgspris, batteriniveau, elbilen og elnettet (i den anden graf også sol og hus). På telefonen bliver boksen stående, til du trykker ved siden af grafen
- **Hvorfor gør planen sådan?**: hver periode forklaret med priser og regnestykke
- **Tjek – er planen fornuftig?**: 7 automatiske tjek, fx at reserven holdes, at netopladning ligger i de billigste
  timer, og at solstrøm først sælges, når batteriet er fuldt

Står et tjek gult, så læs forklaringen under det. Det er ikke nødvendigvis en fejl, men et sted at kigge.

## Wattlas (appen)
| Fane | Indhold |
|---|---|
| **Live** | energiflowet lige nu (også *Batteri → elnet*, når batteriet sælger), hvad strømmen koster, sparet i dag, *Fremad* (hvor længe batteriet rækker og den billigste time) og dagen time for time. [Tryk på en cirkel](#tryk-på-en-cirkel) for at se mere |
| **Planens logik** | planen for de næste 24–48 timer og hvorfor (se ovenfor) |
| **Økonomi** | sparet pr. dag, uge, måned og år, målet (dagens plan; ellers et fast mål), tilbagebetalingstid, en række for salget (i dag, uge, måned, år, i alt, gns. salgspris, egetforbrug af sol), salget de sidste 30 dage og resultater pr. dag |
| **Historik** | produktion, forbrug, salg, køb og batteri pr. måned, 30 dage eller år |
| **Elpris** | købs- og salgspris time for time i dag og i morgen, inkl. tariffer |
| **Solprognose** | prognose mod målt produktion i dag og de næste dage, og (i avanceret) *Plan mod virkelighed*: planen fra kl. 23:50 aftenen før mod det, der blev målt i går, for sol, forbrug og regning |

### Tryk på en cirkel
Cirklerne på *Live* er knapper. Tryk på en, så åbner en boks med tallet lige nu, en graf og flere tal. Øverst i boksen vælger du *Døgn*, *Uge*, *Måned* eller *År*.
Luk den med krydset, *Esc* eller et tryk uden for boksen.

| Cirkel | Det viser boksen |
|---|---|
| **Sol** | hvor strømmen går hen lige nu, hvert anlæg for sig, produceret i dag, og prognosen for i dag og i morgen |
| **Elnet** | om du køber eller sælger, købs- og salgsprisen nu, købt og solgt i dag, hver fase og grænsen pr. fase. I grafen for døgn og uge er køb over 0 og salg under 0 |
| **Hus** | hvor strømmen kommer fra lige nu, hvad den koster, og hvor meget af dagens forbrug der kom fra sol, batteri og elnet |
| **Batteri** | hvor fuldt det er (den stiplede streg er reserven), kWh over reserven, hvornår det er fuldt eller når reserven, opladet og afladet i dag, prisen på strømmen i batteriet, temperatur og spænding |
| **Elbil** | det, laderen gør, det du har valgt, bilens batteri, hvad der mangler, og hvornår den skal lade. Cirklen er der kun, når bilen er sat til eller lader. Under den sidder knappen *Lad nu* (se [Elbil-lader](ELBIL.md#lad-med-det-samme)) |
| **Inverteren** (logoet i midten) | temperatur, status, og om Wattlas styrer. Her er der kun døgn og uge |

Tal, din inverter eller bil ikke melder, bliver ikke vist. *Måned* er de seneste 30 dage, og *År* er de seneste 12 måneder.

| Batteri | Sol |
|---|---|
| ![Boksen Batteri](billeder/boks_batteri.png) | ![Boksen Sol](billeder/boks_sol.png) |
| **Elnet** | **Hus** |
| ![Boksen Elnet](billeder/boks_elnet.png) | ![Boksen Hus](billeder/boks_hus.png) |

Søndag aften kommer der en ugerapport som besked. Den gemmes også og står som *Sidste uge* øverst på fanen Økonomi, til næste søndag –
også når beskeden er swipet væk. I Home Assistants beskeder står kun den nyeste ugerapport (fast id).

**Til egne automationer:**

| Sensor | Hvad |
|---|---|
| `sensor.wattlas_batteri_raekker_til` | tidspunktet, hvor planen når reserven (derefter bruger huset nettet). Når den ikke reserven, er det planens slutning, og egenskaben `hele_planen` er `true`. Også `laveste_soc`, `laveste_kl`, `fuldt_kl` og `tekst` |
| `sensor.wattlas_billigste_time` | starten på den billigste hele time fra næste time og frem (købspris med tariffer), egenskaben `pris` i kr./kWh. Fx: start opvaskeren med en *tidspunkt*-udløser på sensoren |
| `sensor.wattlas_skygge` | i skygge: hvad Wattlas ville have gjort |
| `sensor.wattlas_ugerapport` | søndagens ugerapport: tilstand = søndagens dato, egenskaberne `fra`, `til`, `tekst`, `pv_kwh`, `sparet_kr`, `koeb_kr`, `dyreste_dag`, `dyreste_kr` (hændelsen `wattlas_ugerapport` har de samme felter) |

## Når noget går galt

Wattlas falder altid tilbage til noget sikkert: mangler planen, bruges den gemte reserveplan (højst 2 timer gammel), og
derefter selvforbrug. Mistes målinger eller forbindelsen til inverteren, stoppes netladning, og inverteren sættes til
selvforbrug. Du får en besked, og Wattlas prøver selv igen.

| Du ser | Betyder | Gør dette |
|---|---|---|
| Gul linje øverst: *ikke færdigindstillet* | startspærren er aktiv | sæt de indstillinger, linjen nævner |
| *Inverteren svarer ikke* | ingen nye målinger i 10 min | tjek loggeren/WiFi og inverter-integrationen |
| *Mangler aktuel plan* | EMHASS har ikke lavet en brugbar plan | se beskeden *EMHASS – beregning fejlede* under Notifikationer; tjek EMHASS-app'en, nøglen og at priser og solprognose har data |
| *EMHASS – prognosedata mangler* | solprognosen har huller | se [SOLPROGNOSE.md](SOLPROGNOSE.md). Har du ingen solceller, så vælg det under Konfigurer → Forbindelser |
| *Høj netbelastning* | en fase bruger i 5 minutter mere end hovedsikringen (ikke sat: fasegrænsen + 25 %) under netladning | Wattlas skruer selv ned; sker det tit, så sænk `wattlas_fase_graense_a` |
| *Periode følger ikke planen* | inverterens tidsprogram svarer ikke til det, Wattlas skrev | tjek at "Time of use" er slået til, og at programtiderne er 01, 05, 09, 13, 17 og 21 |
| Et tjek i *Planens logik* er gult | planen ser mærkelig ud | læs forklaringen; ofte er det ok (fx små prisforskelle) |

Er du i tvivl: slå **Wattlas styrer batteriet** fra. Så kører inverteren almindeligt selvforbrug, og intet går i stykker.

## Én eller flere invertere

### Én inverter (det normale)
Wattlas er bygget til **én hybrid-inverter med batteri**, og det er det, de fleste har. Du skal ikke gøre noget
særligt: styrekanalen læser solproduktion, batteri, net og hus fra den ene inverter, og appens energiflow viser
den samlede sol.

### En ekstra inverter uden batteri
Har du også en almindelig streng-inverter (fx et ældre anlæg), afhænger det af, hvor den sidder:

| Tilslutning | Hvad Wattlas gør | Hvad du skal gøre |
|---|---|---|
| **På Deyes GEN-/mikroinverter-port** | tæller den automatisk med i solproduktionen (`…_microinverter_power`) og i planen | intet. Valgfrit: vis den i *Teknik* og i energiflowet (se nedenfor) |
| **Direkte i husets eltavle** (AC-koblet) | Deyes CT ser den som lavere husforbrug. Styringen virker, men uden mere ved Wattlas ikke, at det er sol | vælg *I eltavlen* og dens effekt-sensor i opsætningen , og sørg for at solprognosen dækker begge anlæg |

Slå *Jeg har også en ekstra inverter uden batteri* til i opsætningen (trinnet *Din inverter*), så klarer
Wattlas det hele – også *Teknik*-fanen og energiflowet. Se [BILLEDGUIDE.md](BILLEDGUIDE.md).

Kan streng-inverteren ikke selv begrænse eksport, så kan den afbrydes med et relæ ved negativ salgspris. Se
[eksempler/strenginverter_negativ_pris.yaml](../eksempler/strenginverter_negativ_pris.yaml).

**Solprognose med flere tagflader:** prognosen skal dække al sol, Wattlas kan bruge. Har du én Helios-sensor pr.
tagflade, så læg dem sammen til én sensor i samme format (se [SOLPROGNOSE.md](SOLPROGNOSE.md)).

### To hybrid-invertere med hver sit batteri
Understøttes **ikke** i denne version. Styrekanalen skriver til én inverters tidsprogrammer, og grænserne regnes for
ét batteri. Kører dine invertere i parallel som ét system, hvor den ene er master og styrer begge, kan det virke at
pege styrekanalen på master-inverteren. Det er ikke testet.

## Gode vaner
- Følg **Overvågning** den første uge.
- Vælg dit netselskab under Wattlas → Konfigurer → *Netselskab*, så følger nettarif og afgifter selv med. Ellers ret dem, når de skifter.
- Slå **Wattlas styrer batteriet** fra, før du arbejder på inverteren eller batteriet.
